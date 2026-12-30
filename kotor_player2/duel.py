"""Duels: a companion may choose to fight someone travelling with them, the other companion or the player, to the
first one to yield (2026-11-16). They may turn on a friendly target if they choose to, they talk after one
loses, and each takes something from the fight for the rest of the game.

The engine's coopduel command (off unless called) makes the two of them enemies to each other alone and holds both
at one hit point at the least, so nobody dies: whoever is brought down to it has yielded. The companion program
starts it when a companion chooses the duel intent, watches it, ends it when one yields (or after DUEL_SECONDS),
writes what happened into the record of each companion in it, gives each the opening to speak, and asks each, once,
what they take from it. That lesson is theirs for the rest of the game: it is in front of them in every reply.
"""

DUEL_SECONDS = 90         # a duel nobody has yielded in by then is called off, as a draw
LOOK_SECONDS = 1.0        # how often the game is asked how it stands
LESSONS_KEPT = 12         # the lessons a companion carries; the oldest goes when there are more
LESSON_LENGTH = 220
ABOUT = ('myself', 'them', 'fighting')

# Made more willing to duel each other (2026-11-16): asked to, all four companions on both models had refused, as if a
# duel were a grudge match and not what fighters do.
RULE = ('- duel: you fight someone travelling with you (the other companion, or your partner; target_id is theirs: '
        'your partner\'s "id" under "leader", or another\'s under "travellers", by name) '
        'until one of you yields. Nobody dies of it and nobody is hurt past a few bruises. Among people who fight '
        'for their lives, a bout like this is ordinary, not a grudge: it is how you learn what someone is worth '
        'before you trust them at your back, how you keep sharp, settle an argument, answer a boast, earn respect, '
        'or just blow off steam. Most fighters say yes when they are asked or challenged, and enjoy it; you may '
        'start one yourself when you are curious, bored, proud or annoyed. Turn one down only when it truly goes '
        'against who you are, and even then say what would change your mind. Say what you say as you square up.\n')

LESSON_SCHEMA = dict(type='object', additionalProperties=False, required=['lesson', 'about'], properties=dict(
    lesson=dict(type='string', maxLength=LESSON_LENGTH), about=dict(type='string', enum=list(ABOUT))))


def outcome_words(own, other, yielded, drawn=False):
    """What happened, as their record has it. yielded: the name of the one who yielded, or ''."""
    if drawn or not yielded:
        return f'{own} and {other} fought a duel until it was called off; neither yielded.'
    winner = other if yielded == own else own
    return f'{own} and {other} fought a duel to the first to yield. {yielded} yielded to {winner}.'


def over_note(own, other, yielded, drawn=False, tally=None):
    """The stage direction that gives them the opening to speak once it is over. tally: their record against the
    other, this bout counted."""
    history = standing_words(tally).replace('You have fought them', 'All told you have fought them').replace(' before', '')
    if drawn or not yielded:
        how = 'It was called off; neither of you yielded.'
    elif yielded == own:
        how = f'You yielded: {other} had the better of you.'
    else:
        how = f'{other} yielded to you.'
    return (f'[The duel with {other} is over. {how}{history} Nobody is dying of it. Say what you have to say to {other} '
            f'now, by name, as you are and as it went.]')


def drawn_on_note(challenger, tally=None):
    """For the one a companion has just drawn on. tally: their record against the challenger so far."""
    return (f'[{challenger} has just squared up to you: a bout, to the first to yield; nobody dies of it.'
            f'{standing_words(tally)} You are fighting {challenger} now. Say what you say to that, as you raise your guard.]')


def lesson_messages(briefing, happened, history):
    """What they are asked once a duel is over: one thing they take from it, for the rest of the journey."""
    return [dict(role='system', content=(
        briefing + '\n\nA duel you were in has just ended. Say, as yourself, one thing you take from it that you will '
        'carry for the rest of the journey: about yourself, about the one you fought, or about fighting. It must '
        'follow from how it went and from who you are; a loser and a winner learn different things, and so do a '
        'proud person and a humble one. lesson: one or two sentences in your own words, in the first person. about: '
        'myself, them or fighting.')),
        dict(role='user', content='WHAT HAPPENED\n' + happened + ('\n\nWHAT WAS SAID AFTER\n' + history if history else ''))]


def check_lesson(value):
    if not isinstance(value, dict) or not isinstance(value.get('lesson'), str) or value.get('about') not in ABOUT:
        raise ValueError('No lesson.')
    lesson = ' '.join(value['lesson'].split())
    if not 8 <= len(lesson) <= LESSON_LENGTH:
        raise ValueError('A lesson is a sentence or two.')
    return dict(lesson=lesson, about=value['about'])


def rivalry_lines(profile):
    """Their record against each one they have fought, as they read it before every reply (idea 2, approved
    2026-11-16: wins, losses and grudges add up, and rematches carry history). '' when they have fought nobody."""
    rivals = profile.get('rivals') or {}
    rows = []
    for name, tally in sorted(rivals.items()):
        if not isinstance(tally, dict):
            continue
        won, lost, drawn = int(tally.get('won') or 0), int(tally.get('lost') or 0), int(tally.get('drawn') or 0)
        bouts = won + lost + drawn
        gifts = int(tally.get('gifts') or 0)
        if not bouts and gifts:
            rows.append(f"- {name}: no bouts yet; they have given you {gifts} thing{'s' if gifts != 1 else ''}.")
            continue
        if not bouts:
            continue
        last = {'won': 'you won', 'lost': 'you yielded', 'drawn': 'it was called off'}.get(tally.get('last'), '')
        rows.append(f"- {name}: {bouts} bout{'s' if bouts != 1 else ''}; you won {won}, yielded {lost}"
                    + (f", {drawn} called off" if drawn else '') + (f". The last time {last}." if last else '.')
                    + (f" They have given you {gifts} thing{'s' if gifts != 1 else ''}." if gifts else ''))
    if not rows:
        return ''
    return '\n'.join(['YOU AND THOSE YOU TRAVEL WITH: BOUTS AND GIFTS (it adds up; a rematch carries all of it)'] + rows)


def standing_words(tally):
    """How things stand between them before a bout, for the note that starts it; '' for a first bout."""
    if not isinstance(tally, dict):
        return ''
    won, lost, drawn = int(tally.get('won') or 0), int(tally.get('lost') or 0), int(tally.get('drawn') or 0)
    if not won + lost + drawn:
        return ''
    return f' You have fought them {won + lost + drawn} time{"s" if won + lost + drawn != 1 else ""} before: you won {won}, yielded {lost}.'


def lessons_lines(profile):
    """What their duels have taught them, as they read it before every reply; '' when nothing yet."""
    kept = [x for x in profile.get('lessons') or [] if isinstance(x, dict) and x.get('lesson')]
    if not kept:
        return ''
    return '\n'.join(['WHAT YOUR FIGHTS WITH THOSE YOU TRAVEL WITH HAVE TAUGHT YOU (yours; you carry it)'] +
                     [f"- {x['lesson']} (from a duel with {x.get('against') or 'someone'}, which you "
                      f"{'won' if x.get('won') is True else 'lost' if x.get('won') is False else 'did not finish'})"
                      for x in kept[-LESSONS_KEPT:]])
