"""Loyalty moments (approved idea 7, 2026-11-16): where their trust has carried them, in their own words.

Trusted far enough (the trust at which they may tell their secret), they settle whether they would put themselves in
harm's way for their partner. Trusting them little, they settle whether they keep their distance until it is earned
back. Theirs to say, once each time trust carries them into one of those bands, with a reason in their own voice; read
before every reply while they are in that band, so it shows in what they say. Out of the band, it is over and their
record says so.

Two rules hold: the companion cannot leave the party (2026-11-12), and the mod does not steer who fights
whom (2026-11-17). Whatever they think of their partner, they fight at their side: the game's own combat AI does the
fighting, and nothing here holds them back or picks their target.
"""
from .profile import LOW_TRUST, TRUST_TO_TELL

BANDS = ('low', 'middle', 'high')
WHY_LENGTH = 240
STANCE_SCHEMA = dict(type='object', additionalProperties=False, required=['yes', 'why'], properties=dict(
    yes=dict(type='boolean'), why=dict(type='string')))


def band(trust):
    """Which band of trust they are in: 'low', 'middle' or 'high'."""
    if type(trust) is not int:
        return 'middle'
    return 'high' if trust >= TRUST_TO_TELL else 'low' if trust < LOW_TRUST else 'middle'


def stance_messages(briefing, which, partner, trust):
    """What they are asked on coming into the high or the low band."""
    partner = partner or 'your partner'
    if which == 'high':
        question = (f'You have come to trust {partner} (trust {trust} of 100). Would you put yourself in harm\'s way for '
                    f'them? Trusting someone is not the same as risking your life for them; answer as the person you '
                    f'are.')
    else:
        question = (f'You trust {partner} little (trust {trust} of 100). Do you keep your distance from them until they '
                    f'earn it back? Either way you fight at their side, and you do not leave them; answer as the person '
                    f'you are.')
    return [dict(role='system', content=(
        briefing + '\n\n' + question + ' yes: true or false. why: one or two sentences in your own voice, as you would '
        'say it to them. No numbers and no game terms.')),
        dict(role='user', content='Would you?')]


def check_stance(value):
    if not isinstance(value, dict) or type(value.get('yes')) is not bool:
        raise ValueError('No answer.')
    return dict(yes=value['yes'], why=' '.join(str(value.get('why') or '').split())[:WHY_LENGTH])


def stance_line(name, partner, which, stance):
    """What goes into their record when they have settled it."""
    partner = partner or 'their partner'
    if which == 'high':
        said = (f'{name} trusts {partner} enough now to put themselves in harm\'s way for them.'
                if stance['yes'] else f'{name} trusts {partner} now, but would not put themselves in harm\'s way for them.')
    else:
        said = (f'{name} trusts {partner} so little that they keep their distance until it is earned back.'
                if stance['yes'] else f'{name} trusts {partner} little, but does not hold it against them.')
    return said + (' Their reason: "' + stance['why'] + '"' if stance.get('why') else '')


def ended_line(name, partner, which):
    """What goes into their record when their trust has carried them out of the band it was settled for."""
    partner = partner or 'their partner'
    if which == 'low':
        return f'{name} no longer keeps their distance from {partner}: {partner} has earned back some of their trust.'
    return f'{name} no longer trusts {partner} as far as they did.'


def stance_brief(profile):
    """What they read before every reply about it; '' when nothing is settled for the band they are in."""
    stance = profile.get('loyalty')
    bond = profile.get('bond') or {}
    if not isinstance(stance, dict) or stance.get('band') != band(bond.get('trust')) or stance.get('band') == 'middle':
        return ''
    if stance['band'] == 'high':
        habit = ('You would put yourself in harm\'s way for your partner.'
                 if stance.get('yes') else 'You trust your partner, but you would not put yourself in harm\'s way for them.')
    else:
        habit = ('You keep your distance from your partner until they earn it back.'
                 if stance.get('yes') else 'You trust your partner little, but you do not hold it against them.')
    return ('HOW FAR YOU WOULD GO FOR YOUR PARTNER (yours; you know it of yourself)\n' + habit +
            (' Why: ' + stance['why'] if stance.get('why') else '') +
            ' Whatever you think of them, you fight at their side.')
