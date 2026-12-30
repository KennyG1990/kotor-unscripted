"""Their discipline: how they fight, as much a part of them as their temper.

What they fight with is part of their personality (2026-11-15): generated with them, left to chance or picked by the
player, and it dictates their combat style, meaning the weapons they use and, if they have the Force, the powers they
use by the side they are on (a light-side companion does not use Force lightning).

What they fight with is chosen once, at creation: by the player on the game's own conversation screen, or, left to
chance, by them, from their own life. It is kept beside their sheet. What they hold, what they learn at a level and
what the game's brain may use in a fight all follow it. Which powers they may use follows the side the game itself
says they are on (their own alignment, 0 dark to 100 light), so that it moves when they do.
"""
ARMS = ('pistol', 'two_pistols', 'rifle', 'heavy', 'blade', 'two_blades', 'double_blade', 'baton', 'lightsaber')
WORDS = dict(pistol='a blaster pistol', two_pistols='a blaster pistol in each hand', rifle='a blaster rifle',
             heavy='a heavy weapon', blade='a single blade', two_blades='a blade in each hand',
             double_blade='a double-bladed weapon', baton='a baton or a staff, and their fists',
             lightsaber='a lightsaber')
CHOICES = (('pistol', 'A blaster pistol.'), ('rifle', 'A blaster rifle.'), ('blade', 'A blade.'),
           ('two_blades', 'A blade in each hand.'), ('heavy', 'Something heavy.'))
WHY_LENGTH = 240
SCHEMA = dict(type='object', additionalProperties=False, required=['arms', 'why'], properties=dict(
    arms=dict(type='string', enum=list(ARMS)), why=dict(type='string')))
LIGHT, DARK = 60, 40          # their alignment at or above, or at or below, this is a side
HOLD_DARK, HOLD_LIGHT = 32, 64


def clean(value):
    """Their discipline as kept, or None when it is not one."""
    if not isinstance(value, dict) or value.get('arms') not in ARMS:
        return None
    return dict(arms=value['arms'], why=' '.join(str(value.get('why') or '').split())[:WHY_LENGTH],
                chosen_by=value.get('chosen_by') if value.get('chosen_by') in ('player', 'them') else 'them')


def check(value):
    kept = clean(value)
    if kept is None:
        raise ValueError('no answer about what they fight with')
    return kept


def messages(briefing, can_do='', chosen=None):
    """What they are asked, once: what they fight with and why, from their own life. chosen: what the player picked
    for them, which they then only explain."""
    system = ('Every fighter has a way of fighting that is theirs: what they reach for when it starts, learned from the '
              'life they have lived. Say what that is for the person described below, and why, from their history and '
              'their work. Not what would be strongest; what they would actually carry.\n'
              'arms is one of: ' + '; '.join(f'{key} ({WORDS[key]})' for key in ARMS) + '. Only someone trained as a Jedi '
              'fights with a lightsaber.\n'
              '"why" is one or two sentences in their own voice, as they would say it to the one they travel with. No '
              'game terms.\n\n' + briefing + ('\n\n' + can_do if can_do else ''))
    user = (f"Your partner knows you fight with {WORDS[chosen]}: give that as arms, and say why it is yours."
            if chosen in ARMS else 'What do you fight with?')
    return [dict(role='system', content=system), dict(role='user', content=user)]


def line(name, kept):
    """Their discipline as their record keeps it."""
    return (f"{name} fights with {WORDS[kept['arms']]}." + (f" Their reason: \"{kept['why']}\"" if kept.get('why') else ''))


def fits(arms, kind):
    """Whether a kind of weapon (a row of the game's base items, as coopfightfacts gives it) is of their discipline."""
    kind = kind or {}
    label, wield = str(kind.get('label') or '').lower(), kind.get('wield')
    if 'saber' in label:
        return arms == 'lightsaber'
    return dict(pistol=wield == 4, two_pistols=wield == 4, rifle=wield == 5, heavy=wield == 6,
                blade=wield == 2, two_blades=wield == 2, double_blade=wield == 3,
                baton=wield == 1 or 'staff' in label or 'club' in label).get(arms, False)


def hands(arms):
    """How a discipline holds its weapons: 'two' or 'one' (the other hand empty), or None (both on one weapon)."""
    return 'two' if arms in ('two_pistols', 'two_blades', 'double_blade') else None if arms in ('rifle', 'heavy') else 'one'


def side(alignment):
    """'light', 'dark' or None, by the game's own measure of them (0 dark to 100 light)."""
    if type(alignment) is not int:
        return None
    return 'light' if alignment >= LIGHT else 'dark' if alignment <= DARK else None


def holds(alignment):
    """The powers of the other side, held back from the game's brain (the engine fork's brainholds)."""
    return dict(light=HOLD_DARK, dark=HOLD_LIGHT).get(side(alignment), 0)


def rule(kept, alignment=None):
    """What a reply and a choice are told of their discipline."""
    if not kept:
        return ''
    said = side(alignment)
    return ('YOUR DISCIPLINE: you fight with ' + WORDS[kept['arms']] + '.' + (f" ({kept['why']})" if kept.get('why') else '') +
            ' Hold a weapon of it whenever you have one, and get better at it.' +
            (' You walk the light side: you will not touch the dark side\'s powers, such as lightning, choking or draining life.'
             if said == 'light' else ' You have given yourself to the dark side: the light side\'s powers are not for you.'
             if said == 'dark' else ''))
