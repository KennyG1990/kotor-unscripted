"""Pazaak with their partner (idea 4, 2026-11-16). A companion may sit down to a game of pazaak
with the player. The game deals, shows the player's side on the player's own screen, and keeps the score; the
companion plays its own cards, one small Player2 call a turn, and may talk while it plays.

Stakes (2026-11-16): play for fun unless credits are negotiated; the companion's credits are not the player's, and it
cannot invent credits. A game is for nothing unless the two agreed on credits
(the intent's stake). What the companion stakes is its own purse, which the engine keeps apart from the player's, and
never more than it holds; the engine settles it, so a game moves credits between the two and makes none.

The engine's companionpazaak command (off unless called) starts the game and takes the companion's moves; a turn with
no move in 20 s is played by the game's own opponent, so a game never stalls. The model picks each move; the game
says whether it was legal.
"""

PLAY_LOOK = 1.0          # how often the game is asked how the table stands
MOVE_CALLS = 24          # at most this many calls a game (about 12 joules); the game's own play takes the rest
# (seen in a hidden game, 2026-11-17: a long first-to-three match took 16 calls and needed more)
SAY_LENGTH = 160
HOW = ('none', 'plus', 'minus', '+1', '+2', '-1', '-2')
STAKE_MOST = 100000

RULE = ('- pazaak: you sit down to a game of pazaak with your partner (target_id is your partner\'s "id" under '
        '"leader"). You play your own cards and the game keeps the score. It is for fun unless the two of you have '
        'agreed on credits: then "skill" is that many credits as digits, and "0" otherwise. Credits come only from your '
        'own purse, never your partner\'s and never more than you hold; the game settles it. Say what you say as you '
        'sit down.\n')

MOVE_SCHEMA = dict(type='object', additionalProperties=False, required=['action', 'hand_index', 'how', 'say'], properties=dict(
    action=dict(type='string', enum=['play', 'end', 'stand']),
    hand_index=dict(type='integer'),
    how=dict(type='string', enum=list(HOW)),
    say=dict(type='string', maxLength=SAY_LENGTH)))


def stake_of(skill):
    """The credits an intent stakes: digits in its skill field, 0 for a game for fun."""
    text = str(skill or '0').strip()
    if not text.isdigit() or len(text) > 6:
        raise ValueError('a stake is a number of credits, or 0 for a game for fun')
    return min(int(text), STAKE_MOST)


def table_words(state, partner):
    """The table as the companion sees it, in plain words, from what the engine reports."""
    me, them = state.get('companion') or {}, state.get('player') or {}

    def board(side):
        cards = side.get('board') or []
        return (', '.join(str(c) for c in cards) or 'nothing yet') + f' (total {side.get("total", 0)})'
    hand = []
    for card in me.get('hand') or []:
        state_word = 'used' if card.get('used') else 'playable' if card.get('playable') else 'not playable now'
        hand.append(f'[{card.get("i")}] {card.get("card")}{card_words(card.get("card"))} ({state_word})')
    lines = [f'Your board: {board(me)}' + ('; you have stood' if me.get('stood') else ''),
             f'{partner}\'s board: {board(them)}' + ('; they have stood' if them.get('stood') else ''),
             f'Sets won: you {me.get("sets", 0)}, {partner} {them.get("sets", 0)}. First to three takes the game.',
             'Your hand: ' + ('; '.join(hand) or 'empty'),
             f'You may end your turn: {"yes" if state.get("canEndTurn") else "no"}. You may stand: {"yes" if state.get("canStand") else "no"}.']
    if state.get('wager'):
        lines.append(f'At stake: {state["wager"]} credits.')
    else:
        lines.append('Nothing is at stake: this one is for fun.')
    return '\n'.join(lines)


def card_words(text):
    """What a side-deck card does, from how the engine names it. Seen 2026-11-17: a plain +3 was played 'as minus'
    (\"Three off\"), so the hand says which cards only add or only take away."""
    text = str(text or '')
    if text.startswith('+-'):
        return ', played as plus or minus'
    if text.startswith('+'):
        return ', adds only'
    if text.startswith('-'):
        return ', takes away only'
    return ''


def same_turn(asked, now):
    """Whether the table still stands as it did when they were asked: still their turn, with the same boards and
    hand. A move chosen for one board is never played on another."""
    if not now.get('active') or not now.get('companionTurn'):
        return False

    def seen(state):
        me, them = state.get('companion') or {}, state.get('player') or {}
        return ([list(side.get('board') or []) + [side.get('total'), bool(side.get('stood')), side.get('sets')] for side in (me, them)],
                [(c.get('i'), c.get('card'), bool(c.get('used'))) for c in me.get('hand') or []])
    return seen(asked) == seen(now)


def move_messages(briefing, name, partner, state, history=''):
    return [dict(role='system', content=(
        briefing + f'\n\nYou are playing pazaak with {partner}, and it is your turn. In pazaak each side draws a card '
        'from the main deck at the start of its turn; the aim is a total of 20, or nearer to 20 than the other side, '
        'without going over. On your turn you may play one card from your hand (a +-N card is played as plus or '
        'minus), then end your turn, or stand to keep your total for this set. Play to win, as yourself: a careful '
        'player and a reckless one play differently.\n'
        'action: "play" one card of your hand, "end" your turn, or "stand". hand_index: the card\'s number in [ ], '
        'or -1. how: "plus" or "minus" for a +-N card, "none" otherwise. say: at most one short line you say aloud '
        'as you play, or "" to say nothing; you may bluff about your hand, the cards stay as they are.')),
        dict(role='user', content='THE TABLE\n' + table_words(state, partner) +
             ('\n\nWHAT WAS SAID LATELY\n' + history if history else ''))]


def check_move(value, state):
    """The command a move is to the engine (companionpazaak ...), or ValueError when it is not one the table allows."""
    if not isinstance(value, dict) or value.get('action') not in ('play', 'end', 'stand'):
        raise ValueError('no move')
    if value['action'] == 'end':
        if not state.get('canEndTurn'):
            raise ValueError('you cannot end your turn now')
        return 'end'
    if value['action'] == 'stand':
        if not state.get('canStand'):
            raise ValueError('you cannot stand now')
        return 'stand'
    index = value.get('hand_index')
    card = next((c for c in (state.get('companion') or {}).get('hand') or [] if c.get('i') == index), None)
    if type(index) is not int or not card or not card.get('playable'):
        raise ValueError('that card cannot be played now')
    how = value.get('how') or 'none'
    text = str(card.get('card') or '')
    if text.startswith('+-'):
        return f'play {index} ' + ('minus' if how == 'minus' else 'plus')
    if (text.startswith('+') and how == 'minus') or (text.startswith('-') and how == 'plus'):
        raise ValueError('that card cannot be played that way: ' + text + (' only adds' if text.startswith('+') else ' only takes away'))
    if text.startswith('special') and how in ('+1', '+2', '-1', '-2'):
        return f'play {index} {how}'
    return f'play {index}'


def clean_say(value):
    said = ' '.join(str((value or {}).get('say') or '').split())[:SAY_LENGTH]
    return said


def outcome_words(name, partner, last):
    """What happened, as their record has it. last: the engine's account of the game (companionpazaak state)."""
    result = (last or {}).get('result')
    moved = int((last or {}).get('moved') or 0)
    if result == 'companion_won':
        how = f'{name} won' + (f', and {partner} paid {name} {moved} credits' if moved else '')
    elif result == 'player_forfeited':
        how = f'{partner} gave the game up to {name}' + (f' and paid {moved} credits' if moved else '')
    else:
        how = f'{partner} won' + (f', and {name} paid {partner} {moved} credits from their own purse' if moved else '')
    stake = '' if moved or (last or {}).get('wager') else ' It was for fun; nothing was staked.'
    return f'{name} and {partner} played a game of pazaak. {how}.{stake}'


def over_note(name, partner, last, tally=None):
    """The stage direction that gives them the opening to speak once the game is over."""
    won = (last or {}).get('result') in ('companion_won', 'player_forfeited')
    record = ''
    if tally:
        record = f' All told you have won {tally.get("pazaak_won", 0)} and lost {tally.get("pazaak_lost", 0)} games of pazaak with {partner}.'
    return (f'[The game of pazaak with {partner} is over: you {"won" if won else "lost"}.{record} '
            f'Say what you have to say to {partner} about it, as you are and as it went.]')
