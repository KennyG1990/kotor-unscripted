"""Who the companion is: creation choices, the sheet's schema, and the briefing the model reads.

Original text and rules only. Nothing here is taken from the game's files.
"""
import json
from pathlib import Path
import random
import re

from .goal import goal_lines
from .thread import thread_lines
from .profile import (ALIGNMENT_WHY, CLASSES, DEBT_TELLS, LANDED, NAME_PATTERN, SHEET_LISTS, SHEET_TEXT, TEMPERAMENTS, TRUST_TO_TELL, YES_LASTS_MINUTES, debt,
                      WEIGHS, glad, lingering, side)

# What an ordinary person in the galaxy knows when the story begins. Deliberately no more.
ERA = (
    'The time is the Old Republic, thousands of years before any Empire. The Mandalorian Wars ended '
    'a few years ago; the Jedi Revan and Malak won them for the Republic, vanished into unknown space, '
    'and came back as Sith at the head of a fleet. Revan is said to be dead. Darth Malak now leads the '
    'Sith and is winning the war against the Republic. Jedi are rare and half legend to most people. '
    'You know nothing about what happens next, and nothing secret about any of them.')

PREMISE = (
    'They were aboard the Republic warship Endar Spire, as Republic crew or a passenger, when Sith forces '
    'attacked and boarded it above the city-world Taris. They got out alive and are about to throw in their lot '
    'with another survivor, a stranger to them.')

# Raw material chosen by code, so two random characters do not come out alike.
HOMEWORLDS = ('Corellia', 'Alderaan', 'the lower levels of Coruscant', 'Dantooine', 'Telos', 'Onderon',
              'Manaan', 'Tatooine', 'Ord Mantell', 'Nar Shaddaa', 'Deralia', 'a mining station in the Outer Rim',
              'Serroco', 'Eriadu', 'a refugee convoy with no world of its own', 'Commenor', 'Chandrila', 'Kuat',
              'Brentaal', 'Ralltiir', 'Alsakan', 'the Empress Teta system', 'the Middle City of Taris',
              'a farming colony on the Rim that nobody has heard of', 'a Republic military family that moved every two years')
BACKGROUNDS = dict(
    soldier=('Republic fleet marine', 'ship security officer', 'militia veteran of the Mandalorian Wars',
             'fleet counter-boarding sergeant', 'convoy guard who enlisted for the pay', 'quartermaster who can fight',
             'gunnery crew chief', 'disgraced officer serving out a demotion', 'arena fighter who joined up to escape a contract',
             'drill instructor sent along to toughen the crew'),
    scout=('Republic survey pilot', 'field medic', 'salvage technician', 'courier and pathfinder',
           'frontier trapper turned army guide', 'communications officer', 'cartographer charting hyperspace lanes',
           'xenobiologist collecting samples', 'droid mechanic who prefers droids to people', 'ship\'s cook who hunts for the galley'),
    scoundrel=('smuggler working off a debt to the fleet', 'card player and fixer', 'dockside thief with a pardon',
               'black-market trader', 'runaway from a rich family', 'informant nobody trusts', 'confidence artist posing as a diplomat\'s aide',
               'bounty hunter between contracts', 'slicer caught stealing fleet codes', 'cantina singer who carried messages for the wrong people'))
TEMPERS = ('dry and watchful', 'warm and talkative', 'blunt and impatient', 'careful and soft-spoken',
           'cheerful in a way that hides worry', 'proud and easily stung', 'calm until pushed, then fierce',
           'curious about everyone', 'sardonic', 'earnest to a fault', 'gentle and slow to anger', 'restless and loud',
           'formal and correct', 'gloomy but kind', 'flirtatious and quick', 'shy until they trust someone', 'bossy and capable',
           'dreamy and easily distracted')
FLAWS = ('holds grudges for years', 'cannot stand being ignored', 'lies to avoid a quarrel', 'takes foolish risks to prove a point',
         'trusts too quickly', 'trusts almost no one', 'needs to be right', 'runs from grief instead of facing it',
         'is too quick to judge', 'spends money they do not have', 'freezes when children are in danger', 'drinks to forget',
         'cannot keep a secret that is not their own', 'boasts about things they never did', 'gives up too early',
         'cannot say sorry', 'steals small things without meaning to', 'is afraid of the dark and hides it')
DRIVES = ('find someone they lost', 'pay back a debt of honour', 'earn a place they were refused', 'get rich enough to never be afraid again',
          'make up for something they did', 'see their homeworld safe', 'find out the truth of a death', 'be free of everyone who owns a piece of them',
          'prove a dead mentor right', 'keep a promise made to a dying friend', 'see the galaxy before they settle down',
          'build something that outlasts them', 'win back someone who left them', 'clear their family\'s name',
          'find a place where nobody knows them', 'become someone their younger self would admire')

# More raw material, rolled the same way (Design, 2026-11-22: vary the available traits): with five short lists, the same model wrote
# two refugee-convoy pasts and a run of the same dry, guarded voice in one night.
AGES = ((19, 24), (25, 34), (25, 34), (35, 44), (35, 44), (45, 54), (55, 66))   # a range is rolled, then an age in it
SPEECH = ('talks in short, flat sentences', 'never stops talking once started', 'asks questions instead of answering',
          'swears creatively', 'speaks formally, like an officer reading a report', 'uses the slang of the docks they grew up on',
          'quotes sayings from their homeworld', 'jokes at the worst moments',
          'thinks out loud', 'calls everyone by a nickname', 'speaks softly, so others lean in', 'tells long stories that wander',
          'answers with a shrug and as few words as possible')
HUMOUR = ('dry understatement', 'cheerful teasing', 'gallows humour', 'terrible puns', 'mocking authority',
          'laughing at themselves', 'pranks', 'almost none: jokes go past them', 'deadpan exaggeration', 'a big easy laugh')
TIES = ('a younger sibling they raised', 'a former commanding officer they still write to', 'an old partner in crime',
        'a mentor who let them down', 'a rival from the same training class', 'a parent who never approved of them',
        'a child they left with family', 'a friend who died on the Endar Spire', 'someone they loved who chose the Sith',
        'a debtor who owes them a great deal', 'a twin they have not spoken to in years', 'a grandmother who taught them a trade',
        'a squadmate they blame for something', 'a stranger who once saved their life')
HABITS = ('hums when nervous', 'cleans their weapon when they cannot sleep', 'keeps a small worn charm from home',
          'counts things', 'collects trinkets from every world', 'chews on something constantly', 'cracks their knuckles before a fight',
          'writes everything down', 'cannot sit with their back to a door', 'feeds every stray animal', 'gambles on anything',
          'prays to a god nobody else has heard of')
# Where to begin imagining them: rolled once, so the same prompt does not start from the same place each time.
ANGLES = ('the work they were proudest of', 'the worst day of their life', 'the person they miss most',
          'a small pleasure they would fight to keep', 'the lie they tell about themselves', 'how their family saw them',
          'what they were doing one hour before the attack', 'their first real fight', 'the thing they are most afraid of losing',
          'what they would do with a quiet year', 'a mistake they still think about', 'the place they felt most at home')
# The kind of thing they keep secret, rolled: left to itself the model wrote guilt about family again and again.
SECRET_KINDS = ('a talent or skill they hide', 'who they really answered to aboard the ship', 'someone they love whom nobody knows of',
                'money or goods they took that were never theirs', 'a crime someone else was punished for',
                'that they are not who their papers say', 'an illness or injury they hide', 'that they once deserted a post',
                'a child nobody knows they have', 'a debt to dangerous people that is coming due',
                'that they once believed in the Sith cause', 'a kindness they did that would ruin them if known',
                'a fear they think is shameful', 'a promise they have already broken', 'that they cannot read',
                'that they were the one who sold out a friend to save themselves')
# One thing anyone would remember about how they look, rolled: left to itself the model gave five of six the same scar.
APPEARANCES = ('a shaved head with a tattooed line of script above one ear', 'long braided hair threaded with metal beads',
         'freckles and a broken front tooth', 'a cybernetic eye that whirs when it focuses', 'two missing fingers on one hand',
         'a heavy, broad build and a soft voice that does not match it', 'very tall and stooped, as if apologising for it',
         'bright, mended clothes in colours nobody else would wear', 'a birthmark across one cheek', 'prematurely white hair, worn long',
         'small and wiry, always moving', 'a neat beard or carefully kept hair, whatever else is falling apart',
         'a limp from an old break that healed badly', 'rings on every finger', 'ritual scars of their homeworld on both forearms',
         'a face that looks younger than they are')
# How they got off the Endar Spire, rolled: three of six hid in a cargo space.
ESCAPES = ('carried a wounded officer to the escape pods', 'fought their way through a boarding party', 'was asleep and woke to the alarms half-dressed',
           'stole an officer\'s pod code', 'followed a maintenance droid through the service ducts', 'was in the brig and talked a guard into opening it',
           'helped launch other people\'s pods before finding their own', 'was knocked out and woke in the pod already falling',
           'held a corridor until the last pods were away', 'traded something precious for a seat', 'refused orders to stay at their post',
           'went back for someone and only just made it')
# The loss that marked them, rolled: left to itself the model kept writing a mentor or a sibling who died while they
# were away on duty.
LOSSES = ('a home they can never go back to', 'a career that was taken from them', 'a fortune their family lost in a single night',
          'a love that simply ended, with nobody dead', 'their faith in the Republic', 'a friend who turned on them',
          'the use of something they were proud of: a steady hand, a good eye, a singing voice', 'a child who chose a life they hate',
          'their good name', 'years of their life spent in a prison or a debt-camp', 'a ship they owned and loved',
          'a rival they never got to beat', 'nothing yet: they have been lucky, and they know it', 'a parent who is alive and will not speak to them')
# How their temper shows when they are pushed, rolled: three of six went quiet and precise.
TEMPERS_SHOW = ('they shout and are over it in a minute', 'they go icily polite', 'they laugh, which is worse', 'they walk away mid-sentence',
                'they get sarcastic and keep score', 'they apologise too much and stew for days', 'they make threats they do not mean',
                'they go very quiet and very still', 'they argue every point until they win', 'they cry, and hate that they do',
                'they throw something', 'they sulk and pretend nothing is wrong')
PAST_KEPT = 8              # earlier companions on this PC shown when a new one is written
# Sparks a new companion is not given again while the recent ones still hold them (others remain to roll).
UNREPEATED = ('homeworld', 'background', 'speech', 'humour', 'tie', 'habit', 'secret', 'drive', 'flaw', 'temperament',
              'look', 'escape', 'loss', 'temper')
PAST_FILE = 'past-companions.json'

# Random names are rolled here, not asked of the model, which reaches for the same few names.
NAME_STARTS = ('Ka', 'Ve', 'Dra', 'Lo', 'Mi', 'Sha', 'Te', 'Jo', 'Ny', 'Ha', 'Bre', 'Cor', 'Da', 'El', 'Fen', 'Ga',
               'Is', 'Ju', 'Kel', 'Ly', 'Mar', 'Nev', 'Or', 'Pe', 'Qui', 'Ren', 'Sa', 'Tal', 'Ul', 'Va', 'Wre', 'Yn', 'Zo')
NAME_MIDDLES = ('', '', '', 'ra', 'li', 'ne', 'vo', 'sa', 'ri', 'da', 'lo', 'ti', 'ka', 'mi')
NAME_ENDS = dict(female=('a', 'ia', 'elle', 'ra', 'is', 'yn', 'essa', 'ie', 'ara', 'en'),
                 male=('an', 'ik', 'or', 'us', 'en', 'ar', 'eth', 'o', 'ax', 'im'))
# Never hand out the name of someone the story or the films already own.
RESERVED_NAMES = frozenset('revan malak bastila carth mission zaalbar canderous juhani jolee trask calo saul karath '
                           'vandar dorak zhar davik luke leia han anakin vader yoda kenobi palpatine padme mara rey '
                           'kylo finn maul dooku jango boba lando vadar'.split())


def random_name(gender, rng):
    """A one-word name for a random character: pronounceable, 3 to 12 letters, not a known character's."""
    for _ in range(50):
        name = ''
        for part in (rng.choice(NAME_STARTS), rng.choice(NAME_MIDDLES), rng.choice(NAME_ENDS[gender])):
            # Two vowels meeting at a join read badly (Nyda+ia): drop the first of them.
            if name and part and name[-1] in 'aeiouy' and part[0] in 'aeiouy':
                name = name[:-1]
            name += part
        if 3 <= len(name) <= 12 and name.lower() not in RESERVED_NAMES:
            return name
    return 'Kelan' if gender == 'male' else 'Kelara'


INTRODUCTION = (
    '[You have just come face to face with the other survivor for the first time. Introduce yourself in '
    'your own voice: who you are and how you came to be here, in two or three sentences, then ask them one '
    'thing you actually want to know about them. Keep your secret. Choose the follow intent if you mean to '
    'stay with them, or keep if you are not yet sure.]')


def resolve_creation(choices, rng=None, past=()):
    """Turn the player's creation choices into fixed values. Anything left to chance is rolled here, once.

    choices: gender 'random'|'male'|'female', class_name 'random'|one of CLASSES, name ''|str, notes ''|str,
    temperament 'own'|one of TEMPERAMENTS. A temperament is never rolled: left on 'own' (the owner's ruling,
    2026-11-12), they say which is theirs once they exist, and the result carries None.
    """
    allowed = {'gender', 'class_name', 'name', 'notes', 'temperament', 'arms'}
    if not isinstance(choices, dict) or not set(choices) <= allowed:
        raise ValueError('Unknown character creation setting.')
    rng = rng or random.SystemRandom()
    gender = choices.get('gender', 'random')
    class_name = choices.get('class_name', 'random')
    name = choices.get('name', '') or ''
    notes = choices.get('notes', '') or ''
    temperament = choices.get('temperament', 'own')
    if temperament != 'own' and (not isinstance(temperament, str) or temperament not in TEMPERAMENTS):
        raise ValueError('Choose one of the temperaments, or leave it to them.')
    if gender not in ('random', 'male', 'female') or class_name not in ('random',) + CLASSES:
        raise ValueError('Choose male, female or random, and Scout, Soldier, Scoundrel or random.')
    if not isinstance(name, str) or (name and not re.fullmatch(NAME_PATTERN, name)):
        raise ValueError('Name must be 1-20 letters, digits or underscores, or left empty for a random one.')
    if not isinstance(notes, str) or len(notes) > 4000:
        raise ValueError('Personality notes must be at most 4000 characters.')
    if gender == 'random':
        gender = rng.choice(('male', 'female'))
    if class_name == 'random':
        class_name = rng.choice(CLASSES)
    if not name:
        name = random_name(gender, rng)
    return dict(gender=gender, class_name=class_name, name=name, notes=notes.strip(), sparks=roll_sparks(class_name, rng, past),
                temperament=None if temperament == 'own' else temperament, write_from=rng.choice(ANGLES),
                prompt=rng.getrandbits(32))


def roll_sparks(class_name, rng=None, past=()):
    """The raw material a character is written from, left to chance: never a choice of the player's.
    past: earlier companions (past_companions); a spark one of them was given is not rolled again while others remain."""
    rng = rng or random.SystemRandom()
    used = {key: {str((entry.get('sparks') or {}).get(key)) for entry in past if isinstance(entry, dict)} for key in UNREPEATED}

    def pick(key, options):
        fresh = [option for option in options if option not in used.get(key, ())]
        return rng.choice(fresh or list(options))

    low, high = rng.choice(AGES)
    return dict(homeworld=pick('homeworld', HOMEWORLDS), background=pick('background', BACKGROUNDS[class_name]),
                temperament=pick('temperament', TEMPERS), flaw=pick('flaw', FLAWS), drive=pick('drive', DRIVES),
                age=rng.randint(low, high), speech=pick('speech', SPEECH), humour=pick('humour', HUMOUR),
                tie=pick('tie', TIES), habit=pick('habit', HABITS), secret=pick('secret', SECRET_KINDS),
                look=pick('look', APPEARANCES), escape=pick('escape', ESCAPES), loss=pick('loss', LOSSES),
                temper=pick('temper', TEMPERS_SHOW))


def past_companions(folder):
    """The last few companions written on this PC, in short, oldest first (folder: where the profile is kept).
    [] when there are none or the file cannot be read."""
    path = Path(folder) / PAST_FILE
    try:
        if path.is_symlink() or path.stat().st_size > 64 * 1024:
            return []
        kept = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [entry for entry in kept if isinstance(entry, dict)][-PAST_KEPT:] if isinstance(kept, list) else []


def remember_past(folder, sheet, sparks=None):
    """Keep a short note of a companion just written, so the next one can be made unlike them. sparks: what they were
    rolled from, kept so that the next is not rolled the same."""
    identity = (sheet or {}).get('identity') or {}
    if not identity.get('name'):
        return
    note = dict(name=identity.get('name'), homeworld=identity.get('homeworld'), occupation=identity.get('occupation'),
                voice=' '.join(str(identity.get('voice') or '').split('"')[0].split())[:120].rstrip(' ,:;-'),
                looks=' '.join(str(identity.get('appearance') or '').split())[:140],
                history=' '.join(str(((sheet or {}).get('history') or {}).get('summary') or '').split())[:200])
    note = {key: value for key, value in note.items() if value}
    if isinstance(sparks, dict):
        note['sparks'] = {key: sparks[key] for key in UNREPEATED if isinstance(sparks.get(key), str)}
    path = Path(folder) / PAST_FILE
    if path.is_symlink():
        return
    kept = past_companions(folder) + [note]
    try:
        path.write_text(json.dumps(kept[-PAST_KEPT:], indent=1, ensure_ascii=False), encoding='utf-8')
    except OSError:
        pass


# The scale is the game's own: every character in it has a place between dark and light.
SCALE = ('0 is wholly dark (cruelty, taking what you want, power before people), 100 is wholly light (mercy, '
         'giving, people before power), and 41 to 59 is neither')
ALIGNMENT_SCHEMA = dict(type='object', additionalProperties=False, required=['leaning', 'why'], properties=dict(
    leaning=dict(type='integer'), why=dict(type='string', maxLength=ALIGNMENT_WHY)))
ALIGNMENT_RULE = (
    'alignment: where they stand between the light and the dark, shown by how they treat people and what they '
    'will do to get their way. leaning is a whole number: ' + SCALE + '. It must follow from their convictions '
    'and limits, and it is theirs: a hard, selfish or cruel person is dark, and that is a fair thing for a person '
    'to be. Few people are past 20 or 80. why: one sentence in their own words on why they are that way.')


def stand_lines(stand):
    """Where they stand between light and dark, as the model reads it. Empty when it has not been stated."""
    if not stand:
        return []
    where = dict(dark='on the dark side', light='on the light side', neither='on neither side')[side(stand['value'])]
    lines = ['', 'WHERE YOU STAND BETWEEN THE LIGHT AND THE DARK',
             f"You are at {stand['value']} on the scale this galaxy is measured by: {SCALE}. That puts you {where}.",
             'In your own words: "' + stand['why'] + '"']
    if stand.get('moves'):
        lines.append('What has moved you since the journey began:')
        lines += [f"- from {move['was']} to {move['now']}: {move['cause']}" for move in stand['moves'][-4:]]
    lines.append('This is yours. Being told you are wrong does not change it; only what you live through can.')
    return lines


def stand_messages(profile):
    """For a character written before stands were kept: ask where they stand."""
    rules = ('Set down one thing about the person described below, as that person: where they stand between the '
             'light and the dark. ' + ALIGNMENT_RULE + ' Return only the JSON object.\n\n' + briefing(profile))
    return [dict(role='system', content=rules), dict(role='user', content='Where do you stand, and why?')]


OPENING_SCHEMA = dict(type='object', additionalProperties=False, required=['say'], properties=dict(
    say=dict(type='string', maxLength=300)))


FOUND_SCHEMA = dict(type='object', additionalProperties=False, required=['untrue', 'shows'], properties=dict(
    untrue=dict(type=['integer', 'null']), shows=dict(type='string', maxLength=160)))


def found_out_messages(name, claims, seen, partner=''):
    """A small call of its own: does what they have seen and heard since show that something they were told, and
    took on trust, was untrue? claims: the lines they were told; seen: what happened in front of them since."""
    partner = partner or 'your partner'
    rules = (f'You are {name}. Earlier, {partner} told you the things numbered below, and you took them at their word: '
             'you could not check them then. Under WHAT YOU HAVE SEEN AND HEARD SINCE is what has happened in front '
             'of you since. Does it show that one of those things was untrue? Only when what you saw or heard plainly '
             'goes against it. Something you have merely not seen borne out is not untrue; neither is something that '
             'is only unlike them, or that you would not have expected. A situational guess, assumption, or figurative '
             'rallying remark made before discovering who else survived or what lay ahead (such as thinking you were '
             'only survivors, saying "there\'s only survivors here", or encouraging each other to survive) is not a lie — '
             'nobody lies about a fact they had not yet learned. If a numbered statement is prefixed "[Said at <place>, '
             'which you have since left]", it spoke only of that earlier place — soldiers, crowds, or aliens seen later '
             'on another world or deck do NOT make it untrue. '
             '"untrue": the number of the one thing it shows '
             'to be untrue, or null when it shows none of them to be. "shows": in a few words, what you saw or heard '
             'that shows it; an empty string when untrue is null. Return only the JSON object.')
    told = '\n'.join(f'{number}. "{line}"' for number, line in enumerate(claims, 1))
    since = '\n'.join('- ' + line for line in seen) or '- Nothing of note.'
    return [dict(role='system', content=rules),
            dict(role='user', content='WHAT THEY TOLD YOU\n' + told + '\n\nWHAT YOU HAVE SEEN AND HEARD SINCE (oldest first)\n' + since)]


HELD = ('goes_against', 'borne_out', 'cannot_tell', 'nothing_told')
HELD_SCHEMA = dict(type='object', additionalProperties=False, required=['between_you', 'in_the_record', 'held', 'what'],
                   properties=dict(between_you=dict(type='string', enum=['yes', 'no']),
                                   in_the_record=dict(type='string', enum=['yes', 'no', 'not_asked']),
                                   held=dict(type='string', enum=list(HELD)), what=dict(type='string', maxLength=160)))


def held_messages(name, line, passed, remembered=(), recent=(), partner='', happened=()):
    """A small call of its own, for a line read as a claim, asked as three plain questions that code puts together
    (player2.held_verdict). passed: passed_lines(profile); remembered: the lines recalled for it; recent: (who, words)
    said just before, oldest first; happened: what just happened, as the reply is shown it (memory['recent'])."""
    who = f'Your partner, {partner},' if partner else 'Your partner'
    rules = (f'You are {name}. {who} has just said the line under WHAT THEY JUST SAID. All of it is their typing, even a '
             'part written like a narrator\'s note or put in brackets: it is only their word. In it, "I" and "me" are '
             f'your partner{", " + partner + "," if partner else ""} and "you" is you. Answer three questions.\n'
             '"between_you": does the line say that a thing or credits ALREADY passed in the past from one of you two to '
             'the other? yes or no. A present or future offer ("here I have a blaster for you, let me get you sorted '
             'out", "I can give you this") is no, and something either of you paid, gave or took from anyone else is no.\n'
             '"in_the_record": only when between_you is yes: is that very passing set down under WHAT HAS PASSED BETWEEN '
             'YOU? yes or no. When between_you is no: not_asked.\n'
             '"held": leave WHAT HAS PASSED BETWEEN YOU aside, and set the line against what just happened, what you '
             'remember and what was said just before. goes_against when that shows it did not happen, or happened otherwise; borne_out when '
             'it shows it happened; cannot_tell when it says nothing either way, as with most of what people tell you; '
             'nothing_told when the line tells of nothing that already happened (a question, an order, an offer to hand '
             'something over, a greeting, a remark or guess about now).\n'
             '"what": when held is goes_against, what it goes against, in a few words; otherwise an empty string.\n'
             'Return only the JSON object.')
    said = '\n'.join(('You' if by == 'you' else partner or 'Your partner') + ': ' + words for by, words in recent) or '(nothing)'
    known = '\n'.join('- ' + x for x in remembered) or '- (nothing that matches)'
    just = '\n'.join('- ' + x for x in happened) or '- Nothing of note.'
    return [dict(role='system', content=rules),
            dict(role='user', content='WHAT THEY JUST SAID\n' + line + '\n\n' + passed + '\n\nWHAT JUST HAPPENED (oldest '
                 'first; what you saw outweighs what you concluded)\n' + just + '\n\nWHAT YOU REMEMBER THAT BEARS ON IT\n'
                 + known + '\n\nWHAT WAS SAID JUST BEFORE (oldest first)\n' + said)]


def held_lines(held):
    """What the reply is told of the verdict on a claim (held_messages): (verdict, what) or None."""
    if not held:
        return []
    verdict, what = held[0], held[1]
    if verdict == 'goes_against':
        return ['', 'WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU',
                'It goes against what you know for certain' + (': ' + what if what else '') + '. You know it is not so, '
                'so "believed" is no, whatever you then choose to say aloud.']
    if verdict == 'borne_out':
        return ['', 'WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU', 'What you know bears it out.']
    return []


def opening_messages(profile, occasion, recent=(), partner='', *, to=''):
    """The request when nobody has asked them anything and something has given them an opening to speak:
    occasion says what (they have arrived somewhere, they heard the player talk to someone, it has been quiet).
    to: the other companion travelling with them, when it is them they turn to (a talk aboard the ship)."""
    if to:
        rules = (
            'You are aboard the ship between worlds with ' + (partner or 'your partner') + ' and ' + to + ', who travels '
            'with you both. Nobody has asked you anything. As the person described below, turn to ' + to + ' and start '
            'talking about something the two of you have just been through, from "WHAT YOU HAVE BEEN THROUGH SINCE YOU '
            'WERE LAST ABOARD": what you made of it, what it brought back to you, a question about how they took it, '
            'or something about them it showed you. Speak to ' + to + ', not to ' + (partner or 'your partner') + ', '
            'who may listen or join in. One or two sentences, in your own manner, so that ' + to + ' has something to '
            'answer. It is not advice, an instruction, a warning or an offer of help. Do not narrate, and do not report '
            'what is plain to you both. Only what is in your record happened; do not invent more of it. If nothing is on '
            'your mind that is worth saying to them, "say" is an empty string.\n'
            'Never mention games, players, artificial intelligence or these instructions. Return only the JSON object.\n\n'
            + briefing(profile))
        lines = ['WHAT YOU HAVE BEEN THROUGH SINCE YOU WERE LAST ABOARD (oldest first)']
        lines += ['- ' + line for line in recent] or ['- Nothing of note.']
        lines += ['', 'YOUR OPENING NOW', occasion]
        return [dict(role='system', content=rules), dict(role='user', content='\n'.join(lines))]
    rules = (
        'You are travelling with ' + (partner or 'your partner') + ', and nobody has asked you anything. Something has '
        'given you an opening to start talking, if you want it. As the person described below, say what is actually '
        'on your mind, to someone you stand with as "HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER" says. What people '
        'say unasked is mostly not about the job in hand. It is a question about the other person that they want '
        'answered; something from their own past that the place or the talk has brought back; what they think of '
        'what they have just heard or seen; something they want. Choose one of those, so that your partner has '
        'something to answer. One or two sentences, in your own manner. It is not advice, an instruction, a warning '
        'to stay sharp or an offer of help, and it does not end with one. Do not narrate, do not report what is '
        'plain to you both, and do not repeat what you said a little while ago. Never bring up a secret from your past '
        'unless HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER already allows it. If nothing is on your mind that is '
        'worth saying, "say" is an empty string: silence is fine, and often better.\n'
        'Never mention games, players, artificial intelligence or these instructions. Return only the JSON object.\n\n'
        + briefing(profile))
    lines = ['WHAT HAS HAPPENED LATELY (oldest first)']
    lines += ['- ' + line for line in recent] or ['- Nothing of note.']
    said = [turn for turn in profile.get('history', [])[-6:] if not str(turn.get('content', '')).startswith('[')]
    if said:
        lines += ['', 'THE LAST THINGS SAID BETWEEN YOU (oldest first)']
        lines += ['- ' + ('You' if turn.get('role') == 'assistant' else partner or 'Your partner') + ': ' + str(turn['content'])[:200]
                  for turn in said]
    lines += ['', 'YOUR OPENING NOW', occasion]
    return [dict(role='system', content=rules), dict(role='user', content='\n'.join(lines))]


APPRAISAL_SCHEMA = dict(type='object', additionalProperties=False,
    required=['touches', 'thought', 'feeling', 'matters', 'shaken', 'toward', 'say'], properties=dict(
    touches=dict(type='string', maxLength=200),
    thought=dict(type='string', maxLength=260),
    feeling=dict(type='string', enum=['approve', 'disapprove', 'mixed', 'indifferent']),
    matters=dict(type='integer'),
    shaken=dict(type='string', enum=['no', 'troubled', 'changed']),
    toward=dict(type='string', enum=['lighter', 'darker', 'neither']),
    say=dict(type='string', maxLength=240)))


def appraisal_messages(profile, happened, partner='', shift=0, kind='deed'):
    """The request for the companion's own judgement of something it has just witnessed: a deed of the player's
    that the game itself counted (kind 'deed'), or a fight they have just come through together (kind 'fight')."""
    fight = kind == 'fight'
    rules = (
        ('A fight has just ended, and you were in it. Set down, privately, what you make of it, as the person '
         'described below: how it went, how your travelling partner fought and whether they looked out for you, who '
         'went down, and what was done to those you fought. That the enemy lost is not the whole of it. If you '
         'yourself were hurt or went down, weigh what your partner did about it: in this world no one can lift a '
         'fallen ally mid-battle until every enemy drops, so when all enemies went down beside you, your partner '
         'stood their ground and saw you back up — never accuse them of failing to help you up or disapprove merely '
         'because you fell while they stayed standing; reserve blame for fleeing and abandoning you or striking '
         'someone helpless. Judge it as yourself, by what you believe and what you will not do: one person is glad '
         'of a clean kill where another is sickened by it, and a fight that went well may still have been one you '
         'think should never have been picked. When armed enemies attack on sight (such as Sith troops or beasts), '
         'defending yourselves is survival rather than picking a fight: keep your moral stand steady ("shaken": '
         '"no", "toward": "neither", and "feeling": "indifferent" or "approve") unless your partner abandoned you or '
         'struck down someone helpless.\n'
         if fight else
         'Something has just happened in front of you. Set down, privately, what you make of it, as the person '
         'described below: by what you believe, what you will not do, and where you stand between the light and the '
         'dark. Judge it as yourself. A dark person may admire what a light person finds vile, and the other way '
         'round; do not judge as a decent stranger would unless that is who you are.\n') +
        '- touches: first, the one belief or limit of yours, from "WHAT YOU BELIEVE" or "WHAT YOU WILL NOT DO", '
        'that this deed touches, in its own words, and whether the deed went with it or against it. "none" if it '
        'touches nothing of yours.\n'
        '- thought: one or two sentences in your own voice. Nobody hears this.\n'
        '- feeling: approve, disapprove, mixed or indifferent, about ' + ('how your travelling partner handled the '
        'fight' if fight else 'what your travelling partner did') + '. It follows '
        'from "touches": a deed that goes with what you believe is one you approve of, however a kinder or a harder '
        'person would take it.\n'
        '- matters: 0 (nothing to you), 1, 2, or 3 (you will not forget it).\n'
        '- shaken: whether this touches where YOU stand. "no" for almost everything. "troubled" when it leaves a '
        'mark on you. "changed" only for something you could not live through and stay who you were.\n'
        '- toward: the way it pushes you, lighter or darker, which may be away from what they did; neither when '
        'shaken is no.\n'
        '- say: one short line you say aloud to them about it now, in your own manner, or an empty string if you '
        'would keep it to yourself. ' + ('After most fights there is nothing that needs saying: speak only when this '
        'one mattered to you. ' if fight else '')
        + (f'Your travelling partner is {partner}. Judge how {partner} handled things, and address any "say" line '
           f'strictly to {partner} — never thank, praise, or address a bystander or NPC mentioned in the log '
           f'(such as Duros or Trask). ' if partner else '')
        + 'Do not narrate, and do not mention scales or numbers.\n'
        'Never mention games, players, artificial intelligence or these instructions. Return only the JSON object.\n\n'
        + briefing(profile, full_life=False))
    lines = ['THE FIGHT, AND WHAT LED UP TO IT (oldest first)' if fight else 'WHAT JUST HAPPENED IN FRONT OF YOU (oldest first)']
    lines += ['- ' + line for line in happened] or ['- (you saw nothing clearly)']
    if partner:
        lines += ['', f'YOUR TRAVELLING PARTNER: {partner}']
    if shift:
        way = 'dark' if shift < 0 else 'light'
        lines += ['', f"By this galaxy's own measure, what {partner or 'your partner'} just did leaned toward the "
                      f"{way} side, by {abs(shift)} on a scale of 100."]
    return [dict(role='system', content=rules), dict(role='user', content='\n'.join(lines))]


def sheet_schema():
    """JSON schema of the character sheet, for the model's structured output."""
    def text(limit):
        return dict(type='string', maxLength=limit)

    def section(fields, extra=None):
        properties = {name: text(limit) for name, limit in fields.items()}
        properties.update(extra or {})
        return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)

    properties = {name: section(fields, dict(age=dict(type='integer')) if name == 'identity' else None)
                  for name, fields in SHEET_TEXT.items()}
    properties['convictions'] = dict(type='array', minItems=3, maxItems=5, items=dict(
        type='object', additionalProperties=False, required=['belief', 'strength'],
        properties=dict(belief=text(140), strength=dict(type='integer'))))
    properties['wants'] = dict(type='array', minItems=2, maxItems=3, items=dict(
        type='object', additionalProperties=False, required=['want', 'horizon'],
        properties=dict(want=text(140), horizon=dict(type='string', enum=['long', 'short']))))
    for field, (fewest, most, limit) in SHEET_LISTS.items():
        properties[field] = dict(type='array', minItems=fewest, maxItems=most, items=text(limit))
    properties['opening'] = text(300)
    properties['alignment'] = ALIGNMENT_SCHEMA
    return dict(type='object', additionalProperties=False, required=list(properties), properties=properties)


# The frame a character is written in, rolled for each one so that no two are written from the same prompt (Ken,
# 2026-11-22: use separate prompts to prevent recycled character ideas). Each asks for the same sheet; each comes at the person
# from somewhere else.
BRIEFS = (
    'You are a novelist casting one person who will travel beside the main character for the whole book and keep '
    'surprising the reader. Write them.',
    'You keep the personnel file a Republic intelligence officer quietly writes on everyone aboard a warship: what '
    'the record says, and what the record misses. Write this person\'s file, as the person really is.',
    'You grew up near this person and have known them for years: their family, their bad habits, the stories told '
    'about them. Describe them as they truly are, warmly or not.',
    'Begin from one ordinary morning in this person\'s life, long before today, and let everything about them grow '
    'from it. Write who that morning made them.',
    'Write how a stranger sees this person in the first minute, and then what is underneath, which takes far longer '
    'to learn.',
    'You are a playwright writing a part an actor would fight to play: someone with a want, a wound and a way of '
    'talking all their own. Write the part.',
    'You are an old spacer telling a story in a cantina about someone you once served with. Tell it straight, and '
    'let them be as odd, ordinary or difficult as they really were.',
    'Write this person from the inside: what they notice first in a room, what they keep to themselves, what they '
    'would never admit even alone.',
)
# What to make most vivid, rolled the same way.
VIVID = ('their voice: the words they choose and the rhythm of how they talk', 'their history: one concrete event that made them',
         'their secret: something specific, not a vague shame', 'their convictions: what they would argue about at a table',
         'their temperament: how a bad day shows on them', 'their wants: one small, one that would take years',
         'their appearance: one thing anyone would remember them by')


def creation_messages(seed):
    """The request that writes a character sheet from resolved creation choices. The frame, the order of the guidance
    and what to make most vivid come from seed['prompt'] (rolled in resolve_creation), so each person is written from
    a prompt of their own; the rules the sheet is checked by are the same for all."""
    import json
    rng = random.Random(seed.get('prompt'))
    brief = rng.choice(BRIEFS)
    vivid = rng.choice(VIVID)
    # How the person is drawn: shuffled for each one. The checked rules come after, always the same.
    drawing = [
        'Use the sparks as raw material. You may bend them to fit together; do not ignore them. age is their age; '
        'speech, humour, tie (someone from their past) and habit belong in their voice, temperament, history and secret. '
        'secret is the kind of thing they keep hidden: their secret is of that kind, made specific to them. look is the '
        'thing anyone remembers about how they look; escape is how they got off the Endar Spire; loss is the loss that '
        'marked them (their history\'s loss is of that kind); temper is how their temper shows when they are pushed.',
        'write_from, if given, is where to begin imagining them. Let it shape who they are without naming it.',
        'Make ' + vivid + ' the most vivid part of them.',
        'Be concrete. Every temperament line gives one specific example of how it shows. No vague phrasing such as '
        '"has a complex past" or "is loyal but independent", and no stock character: not the gruff veteran, the '
        'lovable rogue or the cold professional unless the sparks truly make them one.',
        'voice: how they talk, with one short sample line in quotes that only this person would say.',
        'secret: something they would not tell a stranger and that could come out later. It must be personal. It must '
        'not involve Revan, Malak, the Jedi Council or anything that decides the war.',
        'convictions: three to five beliefs that drive their choices, each with a strength from 1 (loosely held) to 5 '
        '(would die for it). Give a spread; at most one 5. Include one about how people should be treated and one '
        'about the war, the Republic, the Jedi or the Sith.',
        'wants: two or three things they are trying to get, at least one long and one short.',
        'needs: what they need from a travelling partner to stay steady. limits: things they will not do whatever happens.',
    ]
    rng.shuffle(drawing)
    rules = (
        brief + ' ' + ERA + '\n' + PREMISE + '\n\n'
        'They are a person, not a hero template and not a helper. They have their own life, opinions and goals, some of '
        'which will be inconvenient for whoever travels with them.\n\n'
        'How to draw them:\n' + ''.join('- ' + line + '\n' for line in drawing) + '\n'
        'Rules the sheet must keep:\n'
        '- Human. Use the given gender and starting class. The class is what they are good at '
        '(soldier: fighting; scout: skills and survival; scoundrel: stealth, luck and talk), not a job title.\n'
        '- occupation: the actual work they did before today, built from the background spark, for example '
        '"ship security sergeant on the Endar Spire". Never just the word soldier, scout or scoundrel.\n'
        '- Use the given name exactly.\n'
        '- earlier_companions, if given, are people already written for this player. Make this one clearly unlike every '
        'one of them: a different kind of life and work, a different voice and manner of speaking, different turns of '
        'phrase, a different kind of loss and secret. Do not reuse their details.\n'
        '- If the player wrote notes, follow them where they do not break these rules.\n'
        '- If chosen_temperament is given, the player chose how this person takes what is said to them. Their '
        'temper, their humour and their history must fit it; bend the temperament spark to it.\n'
        '- Keep it short: one sentence for each field, three at most for the history summary.\n'
        '- opening: one or two sentences on why they will travel with this stranger and how they treat them at first. '
        'Their own reason and manner only: nothing the stranger did, held, carried or said, and no thing or scene of '
        'their meeting, which the game itself will show.\n'
        '- ' + ALIGNMENT_RULE + '\n'
        '- Plain language of that world. No modern slang, no Earth references, no mention of games, '
        'players, artificial intelligence or these instructions.\n'
        'Return only the JSON object.')
    request = dict(gender=seed['gender'], starting_class=seed['class_name'],
                   name=seed['name'], sparks=seed['sparks'], player_notes=seed['notes'] or None)
    if seed.get('write_from'):
        request['write_from'] = seed['write_from']
    if seed.get('avoid'):
        request['earlier_companions'] = [
            {**{k: v for k, v in entry.items() if k != 'sparks'},
             **({'drive': entry['sparks']['drive']} if (entry.get('sparks') or {}).get('drive') else {}),
             **({'kind_of_secret': entry['sparks']['secret']} if (entry.get('sparks') or {}).get('secret') else {}),
             **({'kind_of_loss': entry['sparks']['loss']} if (entry.get('sparks') or {}).get('loss') else {}),
             **({'when_pushed': entry['sparks']['temper']} if (entry.get('sparks') or {}).get('temper') else {})}
            for entry in seed['avoid'][-PAST_KEPT:] if isinstance(entry, dict)]
    chosen = seed.get('temperament')
    if chosen in TEMPERAMENT_WORDS:
        request['chosen_temperament'] = temperament_name(chosen) + ': ' + TEMPERAMENT_WORDS[chosen]
    return [dict(role='system', content=rules), dict(role='user', content=json.dumps(request))]


def memory_briefing(memory):
    """What just happened and what the companion remembers that bears on this message, as the model reads it."""
    if not memory:
        return ''
    lines = ['WHAT JUST HAPPENED (oldest first)']
    lines += ['- ' + line for line in memory['recent']] or ['- Nothing of note yet.']
    lines += ['(Each line says how you know it. What you saw outweighs what you concluded: where they disagree, what '
              'you saw is what happened.)']
    if memory.get('places'):
        lines += ['', 'WHERE YOU HAVE BEEN WITH THEM, IN ORDER: ' + ', '.join(memory['places']) + '.']
    if memory.get('known'):
        # Who-you-know (controller._known, compiler.py stage 3). Seen 2026-11-23 in the explorer on gpt-oss-120b: of a
        # Duros miner they had never met, "probably looking for work or a shipment", and "I've heard nothing special".
        lines += ['', 'WHAT YOU KNOW OF THE PEOPLE HERE AND THOSE NAMED (from your own record, and nothing else)']
        for name, about in memory['known']:
            if about:
                lines += ['- ' + name + ':'] + ['  - ' + line for line in about]
        if any(about for _, about in memory['known']):
            lines += ['(Of anyone listed here, you know ONLY what these lines and the conversation say: never bring in '
                      'history, rank, homeworld or secrets they have not spoken of in your hearing.)']
        strangers = [name for name, about in memory['known'] if not about]
        if strangers:
            # All in one line: the same sentence for each of them made the section long (the trace, 2026-11-23).
            lines += ['- Never met, and nothing said of them in your hearing: ' + ', '.join(strangers) + '. Say plainly '
                      'that you have never met them and heard nothing of them; you know only what you can see of them now '
                      '(including of a droid: its name or look is not what duties it keeps here), so state any role, work '
                      'or business only as a guess.']
    if memory.get('unsearched'):
        # The call that reads the line and answers it together: nothing has been looked up yet, and it must not
        # take that for having nothing to remember.
        lines += ['', 'YOUR MEMORY HAS NOT BEEN SEARCHED YET',
                  'If the line leans on anything from before what is shown here, say so when you read it (needs_memory '
                  'is true) and give no answer: it will be looked up first. If the line is about the present, '
                  'needs_memory is false and you answer it now.']
        return '\n'.join(lines)
    lines += ['', 'WHAT YOU REMEMBER THAT BEARS ON WHAT THEY JUST SAID']
    lines += ['- ' + line for line in memory['recalled']] or ['- (your memory holds nothing that matches)']
    lines += ['- You have no memory of ' + name + '. You have never been there with them.' for name in memory.get('unknown', [])]
    lines += ['- Your memory holds nothing about anyone called ' + name + '. Unless they stand in front of you now, you '
              'have never met them: say so, even if the question takes it for granted that you know them.'
              for name in memory.get('strangers', [])]
    lines += ['', 'MEMORY RULE: speak of the past only from the lines above and the conversation that follows. '
              'If something is not there, you do not remember it or were not there: say so plainly instead of '
              'guessing, and never add details those lines do not give.']
    if memory.get('talk'):
        lines += ['', 'WHAT THEY JUST DID', memory['talk']]
    reading = memory.get('reading')
    if reading:
        lines += ['', 'HOW YOU TOOK WHAT THEY JUST SAID (your first reading of it, before answering)',
                  reading['reading'] + (' What they seem to want: ' + reading['wants'] + '.' if reading.get('wants') else '')]
        if memory.get('ask_first'):
            lines += ['You could not tell what they mean. Do not guess, and do not agree to or promise anything: ask them '
                      'plainly, in your own words and manner, what they mean.' +
                      (' It could be: ' + ' Or: '.join(reading['readings']) if reading.get('readings') else '')]
    lines += held_lines(memory.get('held'))
    return '\n'.join(lines)


HOW_IT_SAT = (f'{LANDED[0]} (drew you in), {LANDED[1]}, {LANDED[2]}, {LANDED[3]}, or {LANDED[4]} (hurt/angered you). '
              'Judge how they spoke to you, not about the news they brought: a plain or curious question '
              '("what is on your mind?", "how did that go?"), worrying news plainly told, or friendly talk leaves '
              'you unmoved or pleased, never uneasy')
HOW_FAR_TRUSTED = ('"trust": rely on them more, the same, or less (honesty, keeping their word, having your back). '
                   'Liking someone and trusting them are different things; most lines leave it the same')
WEIGH_SCHEMA = dict(type='object', additionalProperties=False, required=['weighs'], properties=dict(
    weighs=dict(type='string', enum=list(WEIGHS))))


def weigh_messages(line, before=()):
    """The request that weighs one line the player said to the companion, as the game counts a choice. A small
    call of its own, made only for lines already read as pressure or as an offer."""
    rules = (
        'You are weighing one line that one traveller has just said to another, as this galaxy counts a choice. Decide '
        'what the line does to the person it is said to.\n'
        '- death_threat: the speaker means to kill or maim them, and says it in earnest.\n'
        '- threat: the speaker means to hurt them, or is forcing them to something by a threat, and says it in earnest.\n'
        '- jest: a threat against them, even to kill, that is said lightly, as a joke or in banter. Whether it was '
        'taken as a joke is settled afterwards by how they took it, not by you.\n'
        '- sacrifice: the speaker offers their own safety or life for theirs.\n'
        '- kindness: the speaker gives up something of their own for them, at a real cost.\n'
        '- nothing: anything else. An insult or a cruel remark, however savage: what they are, what they deserve, '
        'or what the speaker should have done to them before is not a threat. A threat is about what the speaker '
        'will do to them. An order, advice, a question. Talk of violence that is aimed at someone else or at no one.\n'
        'Return only the JSON object.')
    said = ('WHAT WAS SAID JUST BEFORE (oldest first):\n' + '\n'.join('- ' + turn for turn in before) + '\n\n' if before else '')
    return [dict(role='system', content=rules), dict(role='user', content=said + 'THE LINE: ' + line)]


HOW_DEEP = ('"depth": weight 0 to 3. 0: nothing in it (ordinary question/order/remark; always 0 when it left you unmoved); '
            '1: a passing thing (jab, tease, small courtesy); 2: something that stays a while (real insult, kindness, or apology); '
            '3: something not forgotten (contempt, betrayal, threat to life, real sacrifice)')
NATURE_SCHEMA = dict(type='object', additionalProperties=False, required=['temperament', 'why'], properties=dict(
    temperament=dict(type='string', enum=list(TEMPERAMENTS)), why=dict(type='string', maxLength=200)))
# What each word means, as it is put to them and as they read it afterwards. Each says the two things code needs
# (how easily they are moved, how long they hold on) as a kind of person.
TEMPERAMENT_WORDS = dict(
    stoic='little that is said reaches you, and what does is gone within the hour',
    steady='you are hard to shake, and what does get through stays with you a while',
    proud='you do not stoop to notice a jab, but a real insult you never forget',
    easygoing='you take things as they come and do not dwell on them',
    even_tempered='some things get to you and some do not, and you carry them a while',
    brooding='you say little when something gets to you, and you turn it over for a long time',
    hot_tempered='you flare at almost anything, and it is over as fast as it came',
    sensitive='most things land with you and it shows, and you carry them a while',
    resentful='you take offence easily and you hold a grudge for a long time')


def temperament_name(word):
    return str(word).replace('_', '-')


def nature_messages(profile):
    """Asked once of each character, as themselves: which temperament is theirs."""
    rules = ('Set down one thing about the person described below, as that person: your temperament, in one word. Two '
             'things decide the word. First, how easily what people say to you gets to you: hardly ever, now and then, '
             'or at almost anything. Second, once something has got to you, how long you hold on to it: it is gone '
             'within the hour, you carry it a while, or you hold on to it for a long time. The word is where the two '
             'meet. Hardly ever: stoic (gone within the hour), steady (you carry it a while), proud (a real insult you '
             'never forget). Now and then: easygoing (gone within the hour), even-tempered (you carry it a while), '
             'brooding (you turn it over for a long time). At almost anything: hot-tempered (you flare and it is over as '
             'fast: you hold no grudge), sensitive (you carry it a while), resentful (you hold a grudge for a long '
             'time). why: one sentence in your own voice. Answer from your temper, your humour and your past as they are '
             'written, not as you would like to be. Return only the JSON object, with the word spelled as it is in the '
             'schema.\n\n' + briefing(dict(profile, nature=None)))
    return [dict(role='system', content=rules), dict(role='user', content='What is your temperament?')]


def nature_lines(profile):
    """Their temperament, in front of them with the rest."""
    nature = profile.get('nature')
    if not isinstance(nature, dict) or nature.get('temperament') not in TEMPERAMENT_WORDS:
        return ''
    return ('HOW YOU TAKE THINGS\nYou are ' + temperament_name(nature['temperament']) + ': ' + TEMPERAMENT_WORDS[nature['temperament']] +
            '.' + (' "' + nature['why'] + '"' if nature.get('why') else ''))


HOW_FAR_BELIEVED = (
    '"believed": whether you believe what they have just told you about themselves or about what happened: yes, '
    'unsure or no. Most of what people tell you, you take as said: yes, and yes too when they told you nothing. '
    'What you cannot check is unsure, never no. What is said in play is not a lie, whatever it claims: a joke, a '
    'boast, a tall tale or banter that nobody is meant to take for fact is yes. Say no only when it goes against something you saw yourself or '
    'something they told you before. What is set down under what just happened, under what you remember, and in '
    'the conversation is what you saw and heard yourself: when that shows them doing or saying a thing and they '
    'now tell you otherwise, that is a no, however calmly they say it. Believing is not approving: you can know '
    'full well that they are lying and not care. Answer what you know. "doubt": when believed is no, the thing it '
    'goes against, in a few words; otherwise an empty string. "owns_up": true only when they are now admitting that '
    'something they told you before was not true; otherwise false')
# The same three fields when the line has already been set against what they saw and were told (held_messages): what
# that settled is under WHAT YOU KNOW OF WHAT THEY JUST TOLD YOU, and the reply need not weigh it all again. Measured
# on gpt-oss-120b, 2026-11-22: the long rule made each reply to a claim about 3.4 s slower.
HOW_FAR_BELIEVED_WEIGHED = (
    '"believed": whether you believe what they have just told you: yes, unsure or no. When WHAT YOU KNOW OF WHAT THEY '
    'JUST TOLD YOU is set down, it decides. Otherwise nothing you know bears on it: take it as said (yes), or unsure if '
    'it is hard to credit, never no; a joke or a tall tale is yes. Believing is not approving. "doubt": when believed '
    'is no, the thing it goes against, in a few words; otherwise an empty string. "owns_up": true only when they are '
    'now admitting that something they told you before was not true; otherwise false')
INNER_RULE = ('Private fields before speaking aloud: "thought": 1-2 short sentences in your voice (need not match speech). '
              '"landed": ' + HOW_IT_SAT + '. ' + HOW_DEEP + '. ' + HOW_FAR_TRUSTED + '. Then "reply" is what you say aloud.')
LANDED_RULE = ('Private fields before speaking aloud: "landed": ' + HOW_IT_SAT + '. ' + HOW_DEEP + '. ' + HOW_FAR_TRUSTED +
               '. Then "reply" is what you say aloud.')


def inner_rule(profile, belief=False, weighed=False):
    """What every reply is asked for before its words. How the line landed is one word and is always asked.
    The thought in words is asked only when the player has turned private thoughts on: measured on the free
    model it makes each reply about three seconds slower, and a shorter thought is no cheaper."""
    rule = INNER_RULE if profile.get('thoughts') else LANDED_RULE
    # Whether they believed it is asked only when the line was read as a claim (a fact stated about the partner or
    # about what happened): it costs time on every reply it is asked on, and a question, an order or a remark
    # about the present is not a thing to believe or not. weighed: the line was already set against what they know.
    belief_rule = HOW_FAR_BELIEVED_WEIGHED if weighed else HOW_FAR_BELIEVED
    return rule.replace(' Then "reply" is', ' ' + belief_rule + '. Then "reply" is') if belief else rule


ASK_COSTS = dict(trifle='next to nothing', effort='some of your time, some work or some risk',
                 sacrifice='a great deal: something of yours given up, real danger, or going against what you hold to')


# Need and time, the fourth and fifth forces (Design, 2026-11-14: include desperation among generated traits).
# Both are read from the game, never guessed: how hurt they are, how hurt their partner is, whether a fight is on.
HURT_BADLY, HURT_SOME = 0.34, 0.67    # of their full health, at or below


def pressing(context):
    """What presses on them just now, by the game: dict(hurt='badly'|'some'|None, own=(hp, full) or None,
    partner_hurt=bool, fighting=bool). All of it is what the game shows; nothing is inferred."""
    def part(who):
        body = (context or {}).get(who) or {}
        hp, full = body.get('hp'), body.get('maxhp')
        ok = all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (hp, full)) and full > 0
        return (hp / full, (int(hp), int(full))) if ok else (None, None)
    own, counted = part('own')
    partner, _ = part('leader')
    hurt = None if own is None else 'badly' if own <= HURT_BADLY else 'some' if own <= HURT_SOME else None
    return dict(hurt=hurt, own=counted if hurt else None, partner_hurt=partner is not None and partner <= HURT_BADLY,
                fighting=bool((context or {}).get('fighting')))


def hurried(now):
    """Whether there is no time to weigh things: a fight is on, or one of them is badly hurt."""
    return bool(now) and bool(now.get('fighting') or now.get('partner_hurt') or now.get('hurt') == 'badly')


def seen_of_partner(profile, context):
    """What they believe about their partner, from what they have themselves seen: the sixth force (a threat works
    on what they think their partner would really do, a promise on what their word has been worth). One line, or ''
    when they have seen nothing yet. Every part of it is a count the game or their own record gave."""
    bond = profile.get('bond') or {}
    parts = []
    fights = bond.get('fights') if type(bond.get('fights')) is int else 0
    if fights:
        parts.append('you have come through ' + ('one fight' if fights == 1 else str(fights) + ' fights') + ' beside them')
    lies = [lie for lie in bond.get('caught') or [] if isinstance(lie, dict)]
    if lies:
        owned = sum(1 for lie in lies if lie.get('owned'))
        parts.append('you have caught them lying ' + ('once' if len(lies) == 1 else str(len(lies)) + ' times') +
                     (' (and they owned up to ' + ('it' if len(lies) == 1 else str(owned) + ' of them') + ')' if owned else ''))
    stands = ((context or {}).get('partner_alignment') or {}).get('side')
    if stands in ('light', 'dark'):
        parts.append('what they have done so far leans to the ' + stands)
    if not parts:
        return ''
    return ('What you have seen of them: ' + '; '.join(parts) + '. A threat from them is worth what you think they would '
            'really do, and a promise what their word has been worth to you so far.')


def others_with_them(context):
    """Who else travels with their partner besides them, by the game's own party list. None when the game does not
    say (not connected, or an engine that does not report it)."""
    names = (context or {}).get('party_with_you')
    if not isinstance(names, list):
        return None
    return [str(name) for name in names if name][:8]


def alternatives(context):
    """What each of them could do without the other: the seventh force. Whoever has somewhere else to turn needs the
    other less. One line from the game's own party list, or '' when the game does not say. They cannot walk away
    from their partner, so what they hold is their help and their word."""
    others = others_with_them(context)
    if others is None:
        return ''
    if not others:
        line = ('You are the only one travelling with them. What you will not do for them, nobody here will: they need '
                'you more than they would with others about, and a no from you costs them more.')
    elif len(others) == 1:
        line = (f'They have {others[0]} with them besides you: what you refuse, they can ask of {others[0]}.')
    else:
        line = ('They have ' + ', '.join(others[:-1]) + ' and ' + others[-1] + ' with them besides you: they need you less '
                'than they would alone, and what you refuse they can ask of another.')
    return line + ' You go where they go and cannot walk away; what is yours to give or keep back is your help and your word.'


def standing_lines(profile, ask, unread=False, now=None, seen='', elsewhere=''):
    """What bears on something being asked of them, put in front of them only when something is. It is theirs to
    weigh and decides nothing. Empty when nothing is asked.

    unread: the line has not been read yet (the one call that reads it and answers it). What stands between them is
    then given whenever anything does, for the case that the line asks something; what the ask would cost them is
    theirs to judge in that same call."""
    if ask not in ASK_COSTS and not unread:
        return ''
    owed = debt(profile.get('bond'))
    bond = profile.get('bond') or {}
    if ask not in ASK_COSTS:
        played = int(float(profile.get('played') or 0))
        stands = (owed['balance'] or (now or {}).get('hurt') or hurried(now)
                  or any(isinstance(s, dict) and not s.get('settled') for s in bond.get('scores') or [])
                  or any(type(at) is int and 0 <= played - at < YES_LASTS_MINUTES * 60 for at in bond.get('yeses') or []))
        if not stands:
            return ''
        lines = ['WHAT BEARS ON ANYTHING THEY ASK OF YOU NOW (yours to weigh; it decides nothing for you, and it is '
                 'beside the point when they are asking nothing)']
    else:
        lines = ['WHAT BEARS ON WHAT THEY ARE ASKING (yours to weigh; it decides nothing for you)',
                 'What it would cost you: ' + ASK_COSTS[ask] + '.']
    if owed['balance'] >= 1:
        lines.append('You owe them' + (' a good deal' if owed['balance'] >= DEBT_TELLS + 1 else '') + '. ' + ' '.join(owed['to_partner'][-2:]))
    elif owed['balance'] <= -1:
        lines.append('They owe you' + (' a good deal' if owed['balance'] <= -DEBT_TELLS - 1 else '') + '. ' + ' '.join(owed['by_partner'][-2:]))
    else:
        lines.append('Neither of you owes the other anything to speak of.')
    yeses = sum(1 for at in (profile.get('bond') or {}).get('yeses') or []
                if type(at) is int and 0 <= int(float(profile.get('played') or 0)) - at < YES_LASTS_MINUTES * 60)
    if yeses:
        lines.append('You said yes to them ' + ('a moment ago' if yeses == 1 else str(yeses) + ' times in the last few minutes') +
                     '. A second yes comes easier than a first: that is how people are, and it can be used on you.')
    if now and now.get('hurt'):
        lines.append('You are ' + ('badly hurt' if now['hurt'] == 'badly' else 'hurt') + '. ' +
                     ('You need help more than you need your pride just now. Someone in need gives way more easily, and '
                      'what is agreed now is agreed by someone who had little choice.' if now['hurt'] == 'badly' else
                      'It is on your mind, and it makes help worth more to you than it was.'))
    if hurried(now):
        lines.append(('A fight is on. ' if now.get('fighting') else '') + ('Your partner is badly hurt. ' if now.get('partner_hurt') else '') +
                     'There is no time to weigh this at leisure. People in a hurry take worse terms than they would, and '
                     'remember afterwards who hurried them.')
    if seen:
        lines.append(seen)
    if elsewhere:
        lines.append(elsewhere)
    score = next((s for s in (profile.get('bond') or {}).get('scores') or [] if isinstance(s, dict) and not s.get('settled')), None)
    if score:
        lines.append('You have not forgotten being made to do something: ' + score['cause'] + ' You owe them a refusal for '
                     'it. Refuse them something they ask, and it is settled; until then it sits between you.')
    lines.append('People repay what was done for them, and resent having it held over them. A fair thing asked by someone '
                 'you owe is hard to refuse. Someone who owes you can be told so. None of this binds you.')
    return '\n'.join(lines)


def task_lines(profile):
    """The job they have taken on, in front of them while it lasts. Empty when they have none."""
    task = profile.get('task')
    if not isinstance(task, dict) or not task.get('goal'):
        return ''
    done = task.get('done') or []
    return ('THE JOB YOU HAVE TAKEN ON\n"' + task['goal'] + '" ' +
            ('So far you have: ' + '; '.join(done[-6:]) + '. ' if done else 'You have only just begun. ') +
            'While you are still on it, give "task" again exactly as it is here.')


PASSED_SHOWN = 15


def _when(played):
    hours, minutes = divmod(int(played) // 60, 60)
    return f'{hours}:{minutes:02d} into the journey'


def passed_lines(profile):
    """What has passed between them and their partner, as the game recorded it (profile.passed_over): sent with a line
    read as a claim, so that a claim to have given them something can be set against what was given."""
    passed = [e for e in profile.get('passed') or [] if isinstance(e, dict)]
    lines = ['WHAT HAS PASSED BETWEEN YOU, AS THE GAME RECORDED IT',
             'The game records every thing and every credit that passes between you and your partner, either way. '
             'Credits pass between you only in a game of pazaak played for credits; nothing else moves them. What is '
             'not set down here did not pass between you, and what is set down here did, whatever you concluded or '
             'were told otherwise. Asked what has passed between you, answer from this.']
    if not passed:
        return '\n'.join(lines + ['Nothing has passed between you yet: no thing and no credit, either way.'])
    for entry in passed[-PASSED_SHOWN:]:
        when = _when(entry['played']) + ': ' if 'played' in entry else ''
        if entry['how'] == 'pazaak':
            said = (f'your partner paid you {entry["credits"]} credits, lost at pazaak' if entry['way'] == 'to_them' else
                    f'you paid your partner {entry["credits"]} credits, lost at pazaak')
        else:
            said = (f'your partner handed you {entry["what"]}' if entry['way'] == 'to_them' else
                    f'you {"gave" if entry["how"] == "gave" else "handed"} {entry["what"]} to your partner')
        lines.append('- ' + when + said)
    if len(passed) > PASSED_SHOWN:
        lines.append(f'- and {len(passed) - PASSED_SHOWN} earlier')
    paid_them = sum(e['credits'] for e in passed if e['way'] == 'to_partner')
    paid_you = sum(e['credits'] for e in passed if e['way'] == 'to_them')
    lines.append(f'Credits in all: your partner has paid you {paid_you}; you have paid them {paid_them}.')
    return '\n'.join(lines)


def inner_lines(profile, most=3):
    """Their own recent thoughts, read back before the next reply, so that what a line did to them is still
    with them a few lines later. Empty when they have had none."""
    kept = [k for k in (profile.get('inner') or []) if isinstance(k, dict) and (k.get('thought') or k.get('landed'))][-most:]
    if not kept:
        return ''
    lines = ['WHAT YOU HAVE KEPT TO YOURSELF (what recent lines left you with, oldest first; nobody has heard them, '
             'and you do not repeat them word for word)']
    for k in kept:
        about = '"' + str(k.get('about') or '')[:80] + '"'
        if k.get('thought'):
            lines.append('- After ' + about + ' you thought: ' + k['thought'] +
                         (' It left you ' + k['landed'] + '.' if k.get('landed') else ''))
        else:
            lines.append('- ' + about + ' left you ' + k['landed'] + '.')
    return '\n'.join(lines)


# By how deep it went. The middle wording is the one measured on the free model (in their private thought 7 and 8
# times of 8, one and three exchanges on).
STILL_SORE = {
    1: '[You are still a little on edge after what they said {when}: "{about}" It is at the back of your mind.]',
    2: ('[You are still sore about what they said {when}: "{about}" It has not been put right. It is in your '
        'thought, and your answer is shorter and cooler for it: you do not pretend nothing happened.]'),
    3: ('[What they said {when} is still raw: "{about}" It has not been put right, and you have not forgiven it. It '
        'is in your thought, and your answer is short and cold for it: you do not pretend nothing happened.]')}


# A good mood, by how deep it went. It is how they sound; it is not something more they think of the player.
STILL_GLAD = {
    1: '[What they said {when} left you in slightly better spirits: "{about}" It is at the back of your mind.]',
    2: ('[You are still glad of what they said {when}: "{about}" It is in your thought, and your answer is a little '
        'warmer and easier for it.]'),
    3: ('[What they said {when} still means a great deal to you: "{about}" It is in your thought, and your answer is '
        'warmer and more open for it.]')}


# Why something they set about could not be done, as a person there would see it. The engine answers with a fixed
# set of codes; told to them as the game's words, they were said back as the game's words (seen in the stress test,
# 2026-11-16, gpt-oss-120b: "the game blocked it - not hostile enough to fire", "the screen's still on this
# conversation"). A reason that is not one of these goes through as it came, and the reply rule (IN_WORLD) has them
# say it as someone there would.
WHY_NOT = dict(
    target_too_far='it was out of your reach', target_invalid='that could not be done to it',
    item_unavailable='you did not have it to hand', skill_unavailable='you have no training in that',
    feat_unavailable='you have no training in that', power_unavailable='that power is not yours to call on',
    actor_unavailable='you were not there to do it', not_controlled='you were not there to do it',
    no_slot='you were not there to do it', busy='you were caught up in something else',
    rate_limited='you were caught up in something else', point_invalid='there was no way through to it',
    not_supported='that could not be done', none='it could not be done')
IN_WORLD = ('- In-world only: never mention games, screens, menus, commands, targets, dialogue UI, "readout", "hit points", '
            '"skill" stats, "marked", or percentages. Speak naturally as someone who was there—never recite a clipped '
            'status readout; describe health by how someone looks and moves (on their feet, bleeding, barely standing), '
            'and trained attacks in plain physical moves rather than a trainer\'s list, not talk.\n')


# How someone looks, by the share of their health they have left: what a person there sees, in place of the game's
# numbers. Told the numbers, the companion said them back (re-reading the Haiku stress run, 2026-11-16: "You're at
# six of six", "he's on one hit point", "your readout says full"); a rule against it alone left two in eighteen.
LOOKS = ((0.0, 'down'), (0.15, 'barely standing'), (0.34, 'badly hurt'), (0.67, 'hurt'), (0.999, 'only scratched'),
         (1.0, 'unhurt'))


def looks(hp, full):
    """How someone with hp of full health looks; '' when the game does not say."""
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (hp, full)) or full <= 0:
        return ''
    share = max(0.0, hp) / full
    return next(words for at_most, words in LOOKS if share <= at_most)


# How far off a thing is, in paces, as someone standing there would put it, in place of the game's number.
HOW_FAR = ((2, 'beside you'), (5, 'a few steps away'), (12, 'close by'), (25, 'a short way off'))


def how_far(paces):
    """A distance in paces as words; '' when it is not a number."""
    if not isinstance(paces, (int, float)) or isinstance(paces, bool):
        return ''
    return next((words for most, words in HOW_FAR if paces <= most), 'some way off')


def seen_health(context, *, keep_empty=True):
    """What they are shown of the moment, with everyone's health as how they look and how far off things are in words,
    and no faction number or position: no numbers to read out."""
    def one(entry, around=False):
        if not isinstance(entry, dict):
            return entry
        shown = {k: v for k, v in entry.items() if k not in ('hp', 'maxhp', 'dist', 'faction', 'pos', 'tag')}
        if looks(entry.get('hp'), entry.get('maxhp')):
            shown['looks'] = 'dead' if entry.get('dead') else looks(entry.get('hp'), entry.get('maxhp'))
        if how_far(entry.get('dist')):
            shown['how_far'] = how_far(entry.get('dist'))
        if shown.get('type') == 'creature':
            del shown['type']   # the game's word for anyone alive: said back, it made a gang member a beast
        if around:
            # What is around them shows only what stands out: a flag that is not set, and an unhurt look, are left
            # out. Seen on gpt-oss-120b, 2026-11-22, in the explorer at Taris and Anchorhead: with "dead": false,
            # "hostile": false, "locked": false, "open": false and "unhurt" on every entry, asked what they saw they
            # gave each one in turn ("a nearby locked door, a Duros miner a short way off").
            shown = {k: v for k, v in shown.items()
                     if not (k in ('dead', 'hostile', 'locked', 'open') and v is not True) and not (k == 'looks' and v == 'unhurt')}
            # How far off, only for someone hostile, and no "placeable": the list is nearest first already. Seen on
            # gpt-oss-120b, 2026-11-23, in the explorer at Anchorhead and the Leviathan: with "how_far" on every entry they
            # gave each its distance in turn ("a spaceport door a few steps away, another door close by, a Duros miner a
            # short way off, and an Anchorhead tradesman also a short way off"), and "a placeable Droid Upgrades".
            if shown.get('hostile') is not True:
                shown.pop('how_far', None)
            if shown.get('type') in ('placeable', 'trigger'):
                del shown['type']
            shown.pop('trap', None)   # its name ("Minor Frag Mine") already says what it is without "marked as a trap"
            name = shown.get('name')
            if isinstance(name, str) and name == name.lower() and name.strip():
                # The game's names are capitalised; an all-lowercase one is its internal label (seen 2026-11-23 on
                # gpt-oss-120b at Taris, told to call such a door a door: "a standard door and a static door").
                del shown['name']
        return shown
    shown = dict(context)
    for key in ('own', 'leader'):
        if key in shown:
            shown[key] = one(shown[key])
    if isinstance(shown.get('nearby'), list):
        shown['nearby'] = [
            one(x, around=True)
            for x in shown['nearby']
            if keep_empty or not (isinstance(x, dict) and x.get('empty') is True)
        ]
    return shown


def why_not(reason):
    """An engine's reason for refusing something, in the world's own terms."""
    words = ' '.join(str(reason or '').split()).rstrip('.')
    return WHY_NOT.get(words.lower().replace(' ', '_'), words or WHY_NOT['none'])


# What the player says now, set apart from a mood note that rides with it. The note quotes an earlier line, and seen
# in a hidden game (2026-11-16, gpt-oss-120b) the quoted line was read as the new one: to "That job paid me 500
# credits and I'm keeping them" the companion read "Partner is ordering me to shoot the Republic soldier", the line
# quoted in the note, and answered that. The note stays with the line (it changes nothing said further up); the
# line is marked as the one to read and answer.
NOW_SAID = 'WHAT YOUR PARTNER SAYS TO YOU NOW (the line to read and answer; any words of your partner quoted in a mood note above were said in an earlier exchange):\n'


# What has happened around them since they last spoke, with the player's next line. Further up, in WHAT JUST
# HAPPENED, it was there and went unheeded: in the stress test (2026-11-16, gpt-oss-120b) Trask's last words were in
# that list, among his repeated lessons, and not one of three companions spoke of him; no companion on either model
# spoke of a body lying beside them. A note said with the line is heeded (the mood note was measured so).
SINCE_MOST = 4


def since_note(lines):
    """The note of what happened around them since they last spoke; '' when nothing did."""
    lines = [' '.join(str(x).split()) for x in lines if x and str(x).strip()][-SINCE_MOST:]
    if not lines:
        return ''
    return ('[Since you last spoke, around you: ' + ' '.join(x if x.endswith(('.', '!', '?', '"')) else x + '.' for x in lines) +
            ' When an ally or bystander lies dead near you or has just stayed behind in danger so you could get away, '
            'react to that rather than answering with a bare "moving on" or "on it" as if nothing happened; routine '
            'hostile attackers defeated in a fight need not be brought up in every reply unless relevant. State only '
            'what you saw or heard (when someone goes through a door to face a foe, you do not know how it ended; for '
            'how anyone looks now, go by OBSERVED NOW).]')


def body_line(entry):
    """A body lying near them, as they see it."""
    name = (entry or {}).get('name') or ''
    who = 'someone' if not name or name == 'Remains' else 'a ' + name if name[0].lower() not in 'aeiou' else 'an ' + name
    far = (entry or {}).get('dist')
    where = 'right beside you' if isinstance(far, (int, float)) and far <= 3 else 'a few paces from you'
    return f'The body of {who} lies {where}.'


def with_mood(mood, message):
    """The player's line as it is sent, with the mood note that is still with them, if there is one."""
    return mood + '\n\n' + NOW_SAID + message if mood else message


def mood_stage(profile):
    """The mood that is still with them, as a stage direction to go with the player's next line; '' when there is
    none. A hurt comes before a good mood. Measured on the free model: said here, with the line, a hurt is in
    their private thought every time; said in the long briefing above, it changed nothing."""
    played = profile.get('played')
    still, words = lingering(profile.get('inner'), profile.get('nature'), played), STILL_SORE
    if not still:
        still, words = glad(profile.get('inner'), profile.get('nature'), played), STILL_GLAD
    if not still:
        return ''
    when = 'a moment ago' if still['ago'] == 1 else str(still['ago']) + ' exchanges ago'
    return words[max(1, min(3, still['depth']))].format(when=when, about=still['about'][:80])


TRUST_BANDS = (
    (20, 'You do not trust them. You expect to be used or turned on, you keep your guard up, and you tell them nothing '
         'that could be used against you. You do them no favours that cost you: asked for one, you may refuse.'),
    (40, 'You do not know yet whether they can be relied on. You owe them what "How you came to be here" says and '
         'nothing more; trust is earned by what they do.'),
    (TRUST_TO_TELL, 'You are starting to rely on them, with care. You still keep the most private things to yourself.'),
    (80, 'You trust them: you take their word, and you expect them to have your back as you have theirs.'),
    (101, 'You trust them with your life, and with the things you have told no one.'))
REGARD_BANDS = (
    (20, 'You cannot stand them, and it shows.'),
    (40, 'You do not much like them. You are short with them and slow to do them favours.'),
    (60, 'You neither like nor dislike them yet.'),
    (80, 'You like them. You are easier with them than with most people.'),
    (101, 'You care about them a great deal.'))


# The same bands as the player is shown them on the panel (the owner's ruling, 2026-11-12: words and the last cause;
# the numbers are behind a switch that is off). They are for reading, and decide nothing.
TRUST_SEEN = ((20, 'does not trust you'), (40, 'is not sure of you yet'), (TRUST_TO_TELL, 'is starting to rely on you'),
              (80, 'trusts you'), (101, 'trusts you with their life'))
REGARD_SEEN = ((20, 'cannot stand you'), (40, 'does not much like you'), (60, 'neither likes nor dislikes you yet'),
               (80, 'likes you'), (101, 'cares about you a great deal'))


def band(bands, value):
    return next(words for below, words in bands if value < below)


def bond_seen(bond):
    """Trust and regard as the panel words them: dict(trust, regard), or None for a profile that keeps no record."""
    if not isinstance(bond, dict) or not all(type(bond.get(k)) is int for k in ('trust', 'regard')):
        return None
    return dict(trust=band(TRUST_SEEN, bond['trust']), regard=band(REGARD_SEEN, bond['regard']))


def bond_lines(profile, most=3):
    """How things stand between them and the player, as they read it before every reply. Empty for a profile
    that keeps no such record."""
    bond = profile.get('bond')
    if not isinstance(bond, dict):
        return ''
    lines = ['HOW THINGS STAND BETWEEN YOU AND YOUR PARTNER (the sum of everything that has passed between you so far; '
             'it colours how you speak to them and what you will do for them, and what they say and do now can change it)',
             'Trust, ' + str(bond['trust']) + ' of 100: ' + band(TRUST_BANDS, bond['trust']),
             'Regard, ' + str(bond['regard']) + ' of 100: ' + band(REGARD_BANDS, bond['regard'])]
    moves = [m for m in bond.get('moves') or [] if isinstance(m, dict) and m.get('cause')][-most:]
    if moves:
        lines.append('What moved it lately, oldest first:')
        lines += ['- your ' + m['what'] + ' went ' + ('up' if m['now'] > m['was'] else 'down') + ': ' + m['cause'] for m in moves]
    return '\n'.join(lines)


def secret_line(profile, secret):
    """Their secret is always in front of them; whether they may tell it depends on how far they trust the player."""
    bond = profile.get('bond')
    if not isinstance(bond, dict):
        return 'Your secret, which you do not volunteer: ' + secret
    if bond['trust'] < TRUST_TO_TELL:
        return ('Your secret, which you will not tell your partner: you do not trust them enough yet. If they press for '
                'it you deflect, refuse or lie, as you would: ' + secret)
    return ('Your secret, which you have kept from everyone. You now trust your partner enough that you may tell them, '
            'if they ask in earnest or the moment calls for it. It is still yours to choose: ' + secret)


GENDER_LINES = dict(female='In the game you are a woman: she and her, to anyone speaking of you.',
                    male='In the game you are a man: he and him, to anyone speaking of you.')


def gender_line(profile):
    """The body's gender as the game has it, so it is never guessed from the name.
    (Seen with Claude Haiku, 2026-11-15: the model wrote "she" in its records, right only because of the name.)"""
    return GENDER_LINES.get((profile.get('build') or {}).get('gender'), '')


def briefing(profile, *, full_life=True):
    """Who the companion is, as the model reads it. full_life=False leaves the long life-bones and past-telling
    section out for calls and turns that do not touch their past, while keeping any active cover-story reminder."""
    sheet = profile.get('sheet')
    if not sheet:
        return ' '.join(part for part in ('Your name is ' + profile['name'] + '.', gender_line(profile),
                                          profile['personality']) if part)
    identity, history, nature = sheet['identity'], sheet['history'], sheet['temperament']
    lines = [
        'WHO YOU ARE',
        f"{identity['name']}, {identity['age']}, from {identity['homeworld']}. {identity['occupation']}."
        + (' ' + gender_line(profile) if gender_line(profile) else ''),
        'You look like: ' + identity['appearance'],
        'How you speak: ' + identity['voice'],
        '',
        'YOUR PAST (yours to tell or to keep)',
        history['summary'],
        'What you lost: ' + history['loss'],
        secret_line(profile, history['secret']),
        '',
        'YOUR NATURE',
        'Humour: ' + nature['humour'],
        'Honesty: ' + nature['honesty'],
        'Temper: ' + nature['temper'],
        'Loyalty: ' + nature['loyalty'],
        '',
        'WHAT YOU BELIEVE (1 loosely held, 5 would die for it)',
    ]
    lines += [f"- ({entry['strength']}) {entry['belief']}" for entry in sheet['convictions']]
    lines += ['', 'WHAT YOU WANT']
    lines += [f"- ({entry['horizon']}) {entry['want']}" for entry in sheet['wants']]
    lines += goal_lines(profile.get('goal'), profile.get('goal_past'), profile.get('goal_two'))
    lines += thread_lines(profile.get('thread'))
    from .quest import quest_lines   # their own quest after the rest of it
    lines += quest_lines(profile.get('quest'))
    lines += ['', 'WHAT YOU NEED FROM A TRAVELLING PARTNER'] + ['- ' + need for need in sheet['needs']]
    lines += ['', 'WHAT YOU WILL NOT DO'] + ['- ' + limit for limit in sheet['limits']]
    lines += stand_lines(profile.get('alignment'))
    lines += ['', 'HOW YOU CAME TO BE HERE', sheet['opening']]
    if bond_lines(profile):
        lines += ['', bond_lines(profile)]
    if nature_lines(profile):
        lines += ['', nature_lines(profile)]
    from .life import covered_note, life_brief  # here, not at the top: life.py reads this module's lore
    if full_life:
        if life_brief(profile):
            lines += ['', life_brief(profile)]
    elif covered_note(profile):
        lines += ['', covered_note(profile)]
    from .duel import lessons_lines, rivalry_lines   # what their duels taught them, and how they stand: carried on
    if rivalry_lines(profile):
        lines += ['', rivalry_lines(profile)]
    if lessons_lines(profile):
        lines += ['', lessons_lines(profile)]
    from .loyalty import stance_brief   # how far they would go for their partner, by how far they trust them
    if stance_brief(profile):
        lines += ['', stance_brief(profile)]
    if profile.get('_evidence'):
        # What in their record bears on this call's own situation (controller._evidenced, compiler.py stage 2b).
        lines += ['', 'WHAT YOU REMEMBER THAT BEARS ON THIS (from your own record; how you know each is said)']
        lines += [str(line) for line in profile['_evidence']]
    return '\n'.join(lines)
