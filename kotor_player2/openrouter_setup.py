"""Setting up OpenRouter, step by step, for a player (Design, 2026-11-22: ship a player-facing OpenRouter setup).

Run from "Set up OpenRouter.cmd" in the package (tools/setup_openrouter.py). It explains what OpenRouter is and what it
costs, opens OpenRouter's key page in the player's browser when they ask, takes the key as they paste it (never shown,
and only from a keyboard: locker.py) into the encrypted key locker, checks the key with OpenRouter, and lets them pick
a model, with the one these tests found best first. The choice is written to local/player2/openrouter.json (backend.py),
which never holds the key. Run again, it changes the model, replaces the key, or goes back to Player2.

Everything it does is passed in (ask, say, read_key, open_page, check), so it can be tested without a keyboard,
a browser or the network.
"""
import json
from pathlib import Path

from . import backend
from .locker import Locker, LockerError

KEYS_PAGE = 'https://openrouter.ai/settings/keys'
# Measured 2026-11-22 (Notion night-run page, run 44969352952): the same checks on eight models; prices are
# OpenRouter's per million tokens in / out on that day.
MODELS = (
    ('anthropic/claude-haiku-5.5', 'recommended: played the character best in our tests', '$0.10 / $0.50'),
    ('openai/gpt-6-luna', 'good and concise', '$0.10 / $0.50'),
    ('google/gemini-2.5-flash', 'the fastest replies', '$0.30 / $2.50'),
    ('deepseek/deepseek-chat-v3.1', 'good with backstory', '$0.25 / $0.95'),
)
INTRO = """KotOR: Unscripted - setting up OpenRouter
==========================================

Your companion's words come from an AI model. Normally the Player2 app provides it.
OpenRouter is the other way: you use your own OpenRouter account, you choose the model,
and you pay OpenRouter for what you use. You put credit on your account yourself, and calls
stop when it runs out. Each model's price is listed at openrouter.ai/models.

Your key stays on this PC, encrypted in the mod's key locker. Nothing shows it, and it is
sent only to OpenRouter.
"""


_UNSET = object()


def chosen(root):
    """(using OpenRouter, the model named or '', the key the locker holds as 'ending abcd' or None)."""
    kept = backend._kept(root)
    held = Locker(root).held().get('openrouter')
    return kept.get('use') is True, str(kept.get('model') or ''), (f"ending {held.get('ends', '????')}" if held else None)


def write_choice(root, use, model=None, *, layers=_UNSET, efforts=_UNSET, usd_hour_cap=_UNSET):
    """local/player2/openrouter.json: whether to use OpenRouter, default model, and optional per-layer overrides."""
    path = Path(root) / backend.OPENROUTER_FILE
    kept = backend._kept(root)
    kept['use'] = bool(use)
    if model is not None:
        kept['model'] = model
    if layers is not _UNSET:
        cleaned_layers = backend.clean_layers(layers)
        if cleaned_layers:
            kept['layers'] = cleaned_layers
        else:
            kept.pop('layers', None)
    if efforts is not _UNSET:
        cleaned_efforts = backend.clean_efforts(efforts)
        if cleaned_efforts:
            kept['efforts'] = cleaned_efforts
        else:
            kept.pop('efforts', None)
    if usd_hour_cap is not _UNSET:
        cleaned_cap = backend.clean_usd_cap(usd_hour_cap)
        if cleaned_cap is not None:
            kept['usd_hour_cap'] = cleaned_cap
        else:
            kept.pop('usd_hour_cap', None)
    kept.pop('key', None)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(kept, indent=2) + '\n', encoding='utf-8')


def check_key(root):
    """Ask OpenRouter whether the locker's key is good. Returns what it said; raises Player2Error when it is not."""
    from . import locker
    from .player2 import Player2Client
    route = locker.route('openrouter', root)
    try:
        return Player2Client('00000000-0000-0000-0000-000000000000', route=route, root=root).health()
    finally:
        locker.stop_inside()


def pick_model(ask, say):
    say('\nWhich model should your companion use? (OpenRouter price per million tokens, in / out)')
    for n, (name, why, price) in enumerate(MODELS, 1):
        say(f'  {n}  {name}  - {why}, {price}')
    say(f'  {len(MODELS) + 1}  another model: type its name as shown at openrouter.ai/models')
    while True:
        answer = ask(f'Choose 1-{len(MODELS) + 1} (Enter for 1): ').strip()
        if not answer:
            return MODELS[0][0]
        if answer.isdigit() and 1 <= int(answer) <= len(MODELS):
            return MODELS[int(answer) - 1][0]
        name = ask('Model name: ').strip() if answer == str(len(MODELS) + 1) else answer
        if backend.MODEL_NAME.fullmatch(name) and '/' in name:
            return name
        say('That is not a model name. A name looks like anthropic/claude-haiku-5.5.')


def enter_key(root, ask, say, read_key, open_page, check):
    """Steps 1 and 2: an account, then the key. True once a key is stored and OpenRouter accepted it."""
    say('\nStep 1 of 3: an OpenRouter account with credit')
    say('If you have none yet, make one at openrouter.ai and add a few dollars of credit (Settings, Credits).')
    if ask("Press Enter to open OpenRouter's key page in your browser, or type S to skip: ").strip().lower() != 's':
        open_page(KEYS_PAGE)
    locker = Locker(root)
    for attempt in range(3):
        say('\nStep 2 of 3: your key')
        say('On the key page choose "Create Key", copy the key, then paste it here and press Enter.')
        try:
            key = read_key('Paste your OpenRouter key (it will not show as you paste): ').strip()
            if not key:
                say('Nothing was pasted.')
                continue
            if locker.exists():
                passphrase = read_key('Your key locker passphrase: ') if locker.locked() else None
                locker.put('openrouter', key, passphrase)
            else:
                locker.put('openrouter', key, new_passphrase='')
        except LockerError as error:
            say(str(error))
            continue
        finally:
            key = None
        say('Checking the key with OpenRouter...')
        try:
            check(root)
        except Exception as error:   # noqa: BLE001 - whatever went wrong, the player is told and may try again
            say(f'OpenRouter did not accept it: {error}')
            continue
        say('Key accepted.')
        return True
    say('\nThe key was not set up. Run this again when you have one.')
    return False


def run(root, *, ask=input, say=print, read_key=None, open_page=None, check=check_key):
    if read_key is None:
        from .locker import _typed
        import sys
        read_key = lambda prompt: _typed(prompt, sys.stdin)  # noqa: E731
    if open_page is None:
        import webbrowser
        open_page = webbrowser.open
    say(INTRO)
    use, model, key = chosen(root)
    say('Now: ' + (f"OpenRouter, model {model or 'your OpenRouter default'}" if use else 'Player2') +
        (f'; your OpenRouter key is in the locker ({key}).' if key else '; no OpenRouter key yet.'))
    choices = [('1', 'set up OpenRouter' if not key else 'enter a new OpenRouter key')]
    if key:
        choices.append(('2', 'choose a different model'))
        choices.append(('3', 'go back to Player2' if use else 'use OpenRouter again'))
    choices.append(('q', 'quit without changing anything'))
    say('\nWhat would you like to do?')
    for letter, what in choices:
        say(f'  {letter.upper()}  {what}')
    answer = ask('Choose: ').strip().lower()
    if answer == '1':
        if not enter_key(root, ask, say, read_key, open_page, check):
            return 1
        say('\nStep 3 of 3: the model')
        model = pick_model(ask, say)
    elif answer == '2' and key:
        model = pick_model(ask, say)
    elif answer == '3' and key and use:
        write_choice(root, False)
        say('\nDone. Your companion talks through Player2 again. Your OpenRouter key stays in the locker for later.')
        return 0
    elif answer == '3' and key:
        model = model or pick_model(ask, say)
    else:
        say('Nothing was changed.')
        return 0
    write_choice(root, True, model)
    say(f'\nDone. Your companion now talks through OpenRouter, using {model}.')
    say('Memory search by meaning also goes through OpenRouter (a small model, a fraction of a cent a time).')
    say('Start the game with "Play KotOR Unscripted". To change the model or go back to Player2, run this again.')
    return 0
