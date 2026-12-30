"""What is in a container they open, and what becomes of it.

Two faults seen in play on 2026-11-14: they opened a lockbox and the contents never reached the player's inventory,
and asked about a footlocker they named a medpack and power cells they had made up. Both come from one gap: they were told that a thing opened and never what the game holds in it.

So the game says what was in it (the engine fork's takefrom, which gives it to the player as the container screen's
own button would), and that is what they are told, what goes into their record and what the player is shown. Where
the game cannot say, they are told that they do not know.
"""
from collections import Counter

REACH = 4.0          # paces: they are at the container, not merely on their way to it
SHOWN = 3            # kinds of thing named on the game's notice bar before "and more"
UNSEEN = 'What was in it, if anything, the game did not show: it is not known.'
# What every reply is told about containers, so that a question about one is answered from what the game said.
RULE = ('- You cannot see into a chest, a locker or any other container. What one held is only what the game told you '
        'when you opened it, and that is among what you remember. If the game has not told you, say that you have not '
        'looked or do not know. Never name contents yourself.\n')


def clean(taken):
    """What the game said was taken, as dict(container=name, things=[(name, how many)], credits=n)."""
    taken = taken if isinstance(taken, dict) else {}
    counts = Counter()
    for item in taken.get('items') or []:
        if isinstance(item, dict) and str(item.get('name') or '').strip():
            stack = item.get('stack')
            counts[' '.join(str(item['name']).split())[:60]] += stack if type(stack) is int and stack > 0 else 1
    credits = taken.get('credits')
    return dict(container=' '.join(str(taken.get('container') or '').split())[:60], things=sorted(counts.items()),
                credits=credits if type(credits) is int and credits > 0 else 0)


def found(taken, most=None):
    """'Frag Grenade x2, Medpac and 50 credits', or '' when there was nothing."""
    seen = clean(taken)
    parts = [name if count == 1 else f'{name} x{count}' for name, count in seen['things']]
    if seen['credits']:
        parts.append(f"{seen['credits']} credits")
    if most and len(parts) > most:
        parts = parts[:most] + ['more']
    return parts[0] if len(parts) == 1 else ', '.join(parts[:-1]) + ' and ' + parts[-1] if parts else ''


def outcome(taken, partner):
    """What came of opening it, as the record keeps it and as they are told it."""
    things = found(taken)
    if not things:
        return 'It is open now. There was nothing in it.'
    return f"It is open now. In it, by the game: {things}. All of it went into {partner}'s pack."


def notice(name, taken, thing=''):
    """What the player is shown on the game's own notice bar."""
    opened = clean(taken)['container'] or thing or 'it'
    things = found(taken, SHOWN)
    return f'{name} opened {opened}: ' + (things + '. Now in your inventory.' if things else 'nothing in it.')
