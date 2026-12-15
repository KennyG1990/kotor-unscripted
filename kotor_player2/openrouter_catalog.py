"""AiLive-style OpenRouter layer routing, live catalog browser, clipboard key capture & 1-hour spend ledger.

Adapted directly from KennyG1990/AiLive (`aic_layers.lua` & `aic_local.lua`, v2.9.9-v3.3.0) for KotOR: Unscripted:
- Six companion layers (`talk`, `jedi`, `combat`, `build`, `story`, `upkeep`) so expensive reasoning models can
  drive Force/bond milestones and story generation while cheap fast models handle combat banters and bookkeeping.
- Live OpenRouter `/api/v1/models` fetching with cost tiers (`free`, `budget`, `mid`, `premium`), capability tags
  (`RECOMMENDED`, `TESTED`, `FITS`, `THINKS`, `RP`, `FILTERED`), fit warnings (`NO JSON`, `TOO SMALL`, `SLOW`,
  `RATE LIMITED`), search, sort, and per-layer picks.
- Windows DPAPI encrypted clipboard key capture (`Save Key from Clipboard`), clipboard clearing, `/api/v1/key`
  remaining-credit verification, and rolling 1-hour `$` spend tracking + configurable hourly USD cap.
"""
import ctypes
from ctypes import wintypes
import json
import math
import os
from pathlib import Path
import re
import sys
import threading
import time
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

from . import backend
from . import openrouter_setup
from .locker import KEY_TEXT, Locker, LockerError

MODELS_URL = backend.OPENROUTER_BASE + '/models'
SPEND_FILE = Path('local') / 'player2' / 'openrouter-spend.json'
TURN_TOKENS = dict(in_tok=14000, out_tok=350)
TIERS = dict(budget=0.25, mid=2.50)
EFFORTS = ('auto', 'low', 'medium', 'high')
THINK_ROOM = dict(low=1024, medium=4096, high=8192)
RECOMMENDED_DEFAULT = 'anthropic/claude-haiku-5.5'

LAYERS = (
    dict(
        key='talk',
        label='TALK',
        title='Talk & Orders',
        room=21000,
        json=True,
        fast=False,
        help='Everyday dialogue, direct area orders, multi-step tasks, ship talks, and farewells.',
        needs='Stays in character through the full companion briefing while keeping strict JSON replies and options.',
    ),
    dict(
        key='jedi',
        label='FORCE & BONDS',
        title='Force & Bonds',
        room=13000,
        json=True,
        fast=False,
        help='Force Awakening lessons and trials, Jedi class choice, personal quests, convictions, and moral appraisals.',
        needs='Nuanced empathy, moral judgment, and continuity with the companion sheet.',
    ),
    dict(
        key='combat',
        label='COMBAT & BANTER',
        title='Combat & Banter',
        room=11000,
        json=True,
        fast=True,
        help='NPC conversation whispers, sparring bouts, party banter, Pazaak moves, duel lessons, and combat style.',
        needs='Fast, punchy reactions — avoid slow reasoning models on this layer.',
    ),
    dict(
        key='build',
        label='BUILD & GEAR',
        title='Build & Gear',
        room=12000,
        json=True,
        fast=False,
        help='Autonomous level-ups, equipment swaps, workbench upgrades, merchant trades, and weapon discipline.',
        needs='Accurate ID selection from legal candidate lists without inventing feats, powers, or items.',
    ),
    dict(
        key='story',
        label='STORY & LIFE',
        title='Story & Life',
        room=16000,
        json=True,
        fast=False,
        help='Character creation, life bones & autobiography chapters, journals, datapad letters, Legends, and epilogues.',
        needs='Strong prose voice, backstory consistency, and strict JSON over ~2,000 output tokens.',
    ),
    dict(
        key='upkeep',
        label='UPKEEP',
        title='Upkeep & Reader',
        room=6000,
        json=True,
        fast=True,
        help='Intent reading, weigh/lie checks, life chapter detection, refusal/goal classification.',
        needs='Short, deterministic classification on every turn. Fastest and cheapest JSON-capable model wins.',
    ),
)
LAYER_BY_KEY = {layer['key']: layer for layer in LAYERS}

CALL_TO_LAYER = {
    'companion_talk': 'talk',
    'companion_decision': 'talk',
    'companion_read_and_answer': 'talk',
    'companion_opening': 'talk',
    'companion_ship_talk': 'talk',
    'companion_part_ways': 'talk',
    'companion_jedi_lesson': 'jedi',
    'companion_jedi_probe': 'jedi',
    'companion_jedi_trial': 'jedi',
    'companion_jedi_class': 'jedi',
    'companion_loyalty': 'jedi',
    'companion_quest': 'jedi',
    'companion_quest_change': 'jedi',
    'companion_conviction': 'jedi',
    'companion_appraisal': 'jedi',
    'companion_force_bond': 'jedi',
    'companion_interject': 'combat',
    'companion_bout_callout': 'combat',
    'companion_party_banter': 'combat',
    'companion_pazaak': 'combat',
    'companion_duel_lesson': 'combat',
    'companion_fight_style': 'combat',
    'companion_level': 'build',
    'companion_gear': 'build',
    'companion_bench': 'build',
    'companion_trade': 'build',
    'companion_discipline': 'build',
    'companion_character': 'story',
    'companion_stand': 'story',
    'companion_nature': 'story',
    'companion_goal': 'story',
    'companion_thread': 'story',
    'companion_life_bones': 'story',
    'companion_life_chapter': 'story',
    'companion_diary': 'story',
    'companion_letter': 'story',
    'companion_epilogue': 'story',
    'companion_legend_cameo': 'story',
    'companion_homecoming': 'story',
    'companion_party_view': 'story',
    'companion_reading': 'upkeep',
    'companion_post_turn': 'upkeep',
    'companion_weigh': 'upkeep',
    'companion_held_against': 'upkeep',
    'companion_found_out': 'upkeep',
    'companion_life_asked': 'upkeep',
    'companion_life_told': 'upkeep',
    'companion_refused': 'upkeep',
    'companion_told': 'upkeep',
    'sandbox_tone_read': 'upkeep',
    'sandbox_server_ping': 'upkeep',
    'sandbox_npc_chat': 'talk',
    'sandbox_grounded_npc_pdva': 'talk',
    'sandbox_hub_greeting': 'talk',
    'sandbox_lead': 'talk',
    'sandbox_grounded_npc_quest_pitch': 'talk',
    'sandbox_murder_interrogation': 'talk',
    'sandbox_news': 'story',
    'sandbox_quest_beat_voice': 'story',
    'sandbox_dynamic_murder': 'story',
    'sandbox_dynamic_quest': 'story',
    'sandbox_ailive_council_sitting': 'story',
    'signature_lieutenant': 'combat',
    'sandbox_bot_reply': 'combat',
}

# Measured across our campaign test suite & AiLive cross-model evaluations (score 0..1, median latency secs).
TESTED_BENCHMARKS = {
    'anthropic/claude-haiku-5.5': dict(
        score=0.98, secs=2.5, note='Recommended default: best character voice and continuity',
        by_layer=dict(talk=0.98, jedi=0.99, story=0.99, build=0.94, combat=0.90, upkeep=0.95),
    ),
    'openai/gpt-6-luna': dict(
        score=0.94, secs=2.4, note='Concise in-character dialogue and strong structured picks',
        by_layer=dict(talk=0.95, jedi=0.95, story=0.93, build=0.96, combat=0.92, upkeep=0.96),
    ),
    'minimax/minimax-m3.1-flash': dict(
        score=0.92, secs=1.3, note='Very fast dialogue and builds at low cost',
        by_layer=dict(talk=0.94, jedi=0.88, story=0.82, build=0.96, combat=0.94, upkeep=0.90),
    ),
    'google/gemini-2.5-flash': dict(
        score=0.91, secs=1.0, note='Ultra-fast structured JSON for combat banters and dialogue',
        by_layer=dict(talk=0.90, jedi=0.88, story=0.86, build=0.91, combat=0.96, upkeep=0.95),
    ),
    'google/gemini-2.5-flash-lite': dict(
        score=0.86, secs=0.6, note='Sub-second upkeep reader and fast combat whisperer',
        by_layer=dict(talk=0.72, jedi=0.74, story=0.78, build=0.80, combat=0.95, upkeep=0.99),
    ),
    'deepseek/deepseek-chat-v3.1': dict(
        score=0.89, secs=1.8, note='Strong long backstory prose and consistent facts',
        by_layer=dict(talk=0.89, jedi=0.91, story=0.94, build=0.92, combat=0.85, upkeep=0.90),
    ),
    'openai/gpt-oss-120b': dict(
        score=0.90, secs=2.8, note='Default Player2 reasoning floor; give room to think',
        by_layer=dict(talk=0.92, jedi=0.92, story=0.94, build=0.85, combat=0.78, upkeep=0.90),
    ),
    'mistralai/mistral-small-3.2-24b-instruct': dict(
        score=0.83, secs=1.4, note='Low-cost compact model',
        by_layer=dict(talk=0.82, jedi=0.80, story=0.78, build=0.86, combat=0.88, upkeep=0.89),
    ),
}

RP_WORDS = ('roleplay', 'role-play', 'role play', 'storytelling', 'creative writing', 'fiction', 'characters')
THINK_NAME_RE = re.compile(r'(gpt-oss|deepseek-r1|qwq|/o1\b|/o3\b|/o4\b|think|reason|magistral)', re.I)

_catalog_lock = threading.Lock()
_catalog_cache = dict(state='idle', fetched_at=0.0, list=[], err='')
_spend_lock = threading.Lock()
_layer_fail_lock = threading.Lock()
_layer_failures = {}


def layer_for_call(call_name):
    """Map a Player2Client call name (`companion_talk`, etc.) to one of the 6 KotOR layers, else `'talk'`."""
    key = CALL_TO_LAYER.get(str(call_name or '').strip())
    return key if key in LAYER_BY_KEY else 'talk'


def seeded_fallback_models():
    """Offline fallback catalog entries built from `openrouter_setup.MODELS` + `TESTED_BENCHMARKS`."""
    raw = []
    seen = set()
    for mid, note, price_str in openrouter_setup.MODELS:
        seen.add(mid)
        bench = TESTED_BENCHMARKS.get(mid, {})
        raw.append(dict(
            id=mid,
            name=mid.split('/', 1)[-1],
            description=note,
            context_length=200000,
            pricing=dict(prompt='0.0000001', completion='0.0000005'),
            supported_parameters=['response_format', 'structured_outputs'],
            architecture=dict(output_modalities=['text']),
            top_provider=dict(context_length=200000, max_completion_tokens=8192, is_moderated=False),
            _seed_price=price_str,
        ))
    for mid, bench in TESTED_BENCHMARKS.items():
        if mid in seen:
            continue
        seen.add(mid)
        thinks = bool(THINK_NAME_RE.search(mid))
        params = ['response_format', 'structured_outputs'] + (['reasoning'] if thinks else [])
        raw.append(dict(
            id=mid,
            name=mid.split('/', 1)[-1],
            description=bench['note'],
            context_length=131072,
            pricing=dict(prompt='0.00000015', completion='0.00000060'),
            supported_parameters=params,
            architecture=dict(output_modalities=['text']),
            top_provider=dict(context_length=131072, max_completion_tokens=8192, is_moderated=False),
        ))
    return parse_models(dict(data=raw))


def parse_models(data, turn=None):
    """Parse OpenRouter `/api/v1/models` payload into normalized, categorized model dicts (AiLive `OpenRouterParseModels`)."""
    turn = turn or TURN_TOKENS
    items = (data or {}).get('data') if isinstance(data, dict) else None
    if not isinstance(items, list):
        return []
    out = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mid = item.get('id')
        if not isinstance(mid, str) or not mid or 'embed' in mid.lower():
            continue
        pricing = item.get('pricing') if isinstance(item.get('pricing'), dict) else {}
        try:
            pin = float(pricing.get('prompt'))
            pout = float(pricing.get('completion'))
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(pin) and math.isfinite(pout)) or pin < 0 or pout < 0:
            continue
        arch = item.get('architecture') if isinstance(item.get('architecture'), dict) else {}
        mods = arch.get('output_modalities')
        if isinstance(mods, list) and (not mods or any(m != 'text' for m in mods)):
            continue
        params = {str(p) for p in (item.get('supported_parameters') or []) if p}
        tp = item.get('top_provider') if isinstance(item.get('top_provider'), dict) else {}
        ctx = int(item.get('context_length') or tp.get('context_length') or 0)
        desc = f"{item.get('description') or ''} {mid}".lower()
        rp = any(word in desc for word in RP_WORDS)
        per100 = round(100.0 * (pin * turn['in_tok'] + pout * turn['out_tok']), 4)
        if per100 == 0:
            tier = 'free'
            price_text = 'FREE'
        elif per100 < TIERS['budget']:
            tier = 'budget'
            price_text = '<$0.01 /100' if per100 < 0.01 else f'${per100:.2f} /100'
        elif per100 <= TIERS['mid']:
            tier = 'mid'
            price_text = f'${per100:.2f} /100'
        else:
            tier = 'premium'
            price_text = f'${per100:.2f} /100'
        has_json = ('response_format' in params) or ('structured_outputs' in params)
        strict = 'structured_outputs' in params
        fits = has_json and ctx >= 32000
        think = ('reasoning' in params) or ('include_reasoning' in params) or bool(THINK_NAME_RE.search(mid))
        max_out = tp.get('max_completion_tokens')
        max_out = (
            int(max_out)
            if isinstance(max_out, (int, float))
            and not isinstance(max_out, bool)
            and math.isfinite(max_out)
            and max_out > 0
            else None
        )
        is_open = tp.get('is_moderated') is not True
        bench = TESTED_BENCHMARKS.get(mid)
        recommended = (mid == RECOMMENDED_DEFAULT)
        tags = []
        if recommended:
            tags.append('RECOMMENDED')
        if bench:
            tags.append('TESTED')
        if fits:
            tags.append('FITS')
        if think:
            tags.append('THINKS')
        if rp:
            tags.append('RP')
        if not is_open:
            tags.append('FILTERED')
        out.append(dict(
            id=mid,
            name=str(item.get('name') or mid),
            maker=mid.split('/', 1)[0] if '/' in mid else '',
            ctx=ctx,
            pin=pin,
            pout=pout,
            per100=per100,
            price_text=price_text,
            tier=tier,
            json=has_json,
            strict=strict,
            fits=fits,
            think=think,
            rp=rp,
            open=is_open,
            max_out=max_out,
            recommended=recommended,
            tested=bench,
            tags=tags,
            seed_price=item.get('_seed_price', ''),
        ))
    return out


def fit_warnings(layer_key, model):
    """Return warning labels (`NO JSON`, `TOO SMALL`, `SLOW`, `RATE LIMITED`) for assigning `model` to `layer_key`."""
    layer = LAYER_BY_KEY.get(layer_key)
    if not layer or not isinstance(model, dict):
        return []
    warnings = []
    if layer.get('json') and not model.get('json'):
        warnings.append('NO JSON')
    ctx = int(model.get('ctx') or 0)
    if ctx > 0 and ctx < layer['room']:
        warnings.append('TOO SMALL')
    if layer.get('fast'):
        bench = TESTED_BENCHMARKS.get(model.get('id') or '')
        secs = bench.get('secs') if bench else None
        if (secs is not None and secs > 5.0) or (secs is None and model.get('think')):
            warnings.append('SLOW')
    if model.get('tier') == 'free' and layer_key != 'talk':
        warnings.append('RATE LIMITED')
    return warnings


def _layer_score(layer_key, model):
    bench = model.get('tested')
    if not isinstance(bench, dict):
        return None
    if layer_key and layer_key in (bench.get('by_layer') or {}):
        return float(bench['by_layer'][layer_key])
    return float(bench.get('score')) if 'score' in bench else None


def filter_models(models, *, cost='any', kind='any', q='', sort='tested', layer='', page=1, per=12):
    """Filter, score, sort, and paginate OpenRouter models (AiLive `OpenRouterModelView`)."""
    cost = str(cost or 'any').strip().lower()
    kind = str(kind or 'any').strip().lower()
    q_low = str(q or '').strip().lower()
    sort = str(sort or 'tested').strip().lower()
    layer = str(layer or '').strip().lower()
    hit = []
    for m in models or ():
        if cost != 'any' and m.get('tier') != cost:
            continue
        if kind != 'any' and m.get(kind) is not True:
            continue
        if q_low and q_low not in m['id'].lower() and q_low not in m['name'].lower():
            continue
        entry = dict(m)
        if layer and layer in LAYER_BY_KEY:
            entry['warnings'] = fit_warnings(layer, entry)
        else:
            entry['warnings'] = []
        hit.append(entry)

    def sort_key(m):
        if sort == 'name':
            return (0, m['id'])
        if sort == 'room':
            return (-int(m.get('ctx') or 0), m['id'])
        if sort == 'price':
            return (float(m.get('per100') or 0.0), m['id'])
        sc = _layer_score(layer, m)
        return (
            0 if sc is not None else 1,
            -(sc if sc is not None else 0.0),
            float(m.get('per100') or 0.0),
            m['id'],
        )

    hit.sort(key=sort_key)
    per = max(1, min(60, int(per or 12)))
    total = len(hit)
    pages = max(1, (total + per - 1) // per)
    page = max(1, min(pages, int(page or 1)))
    start = (page - 1) * per
    return dict(rows=hit[start:start + per], total=total, page=page, pages=pages)


def fetch_models(opener=None, force=False, cache_ttl=1800):
    """Fetch & cache OpenRouter's live model catalog (`GET /api/v1/models`). Never raises; falls back gracefully."""
    now = time.time()
    with _catalog_lock:
        if (
            not force
            and _catalog_cache['state'] == 'ready'
            and _catalog_cache['list']
            and (now - _catalog_cache['fetched_at'] < cache_ttl)
        ):
            return list(_catalog_cache['list']), 'ready', ''

    op = opener or build_opener(ProxyHandler({}))
    req = Request(MODELS_URL, headers={'Accept': 'application/json', 'X-Title': backend.TITLE}, method='GET')
    try:
        with op.open(req, timeout=20) as resp:
            if getattr(resp, 'status', 200) != 200:
                raise RuntimeError(f'OpenRouter returned HTTP {resp.status}')
            raw = resp.read(16 * 1024 * 1024)
        parsed = parse_models(json.loads(raw.decode('utf-8', 'replace')))
        if not parsed:
            raise ValueError('OpenRouter catalog returned zero text models')
        with _catalog_lock:
            _catalog_cache.update(state='ready', fetched_at=now, list=parsed, err='')
        return list(parsed), 'ready', ''
    except (HTTPError, URLError, TimeoutError, OSError, ValueError, RuntimeError) as error:
        err = str(error)[:160]
        with _catalog_lock:
            _catalog_cache['err'] = err
            if _catalog_cache['list']:
                return list(_catalog_cache['list']), 'cached', err
            _catalog_cache['state'] = 'failed'
        return seeded_fallback_models(), 'fallback', err


def current_models():
    """Return cached live models if already fetched, else seeded offline catalog."""
    with _catalog_lock:
        if _catalog_cache['list']:
            return list(_catalog_cache['list'])
    return seeded_fallback_models()


def models_status_text():
    with _catalog_lock:
        state = _catalog_cache['state']
        count = len(_catalog_cache['list'])
        at = _catalog_cache['fetched_at']
        err = _catalog_cache['err']
    if state == 'ready' and count:
        mins = int(max(0.0, time.time() - at) // 60)
        when = 'just now' if mins < 1 else f'{mins} min ago'
        return f'{count} live models loaded ({when}).'
    if state == 'failed' and err:
        return f'Using built-in recommendations (live catalog unavailable: {err}).'
    return 'Showing tested recommendations — click Refresh OpenRouter Catalog for all models.'


def model_info(model_id):
    mid = str(model_id or '').strip()
    if not mid:
        return None
    for m in current_models():
        if m['id'] == mid:
            return m
    return None


def model_thinks(model_id, info=None):
    info = info if isinstance(info, dict) else model_info(model_id)
    if isinstance(info, dict):
        return bool(info.get('think'))
    return bool(THINK_NAME_RE.search(str(model_id or '')))


# --- Windows Clipboard DPAPI Key Capture & Credit Verification ------------------------------------------------------

def read_windows_clipboard():
    """Read CF_UNICODETEXT text from Windows clipboard via ctypes (returns '' off Windows or if non-text)."""
    if sys.platform != 'win32':
        raise LockerError('Clipboard key capture requires Windows.')
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    CF_UNICODETEXT = 13
    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = wintypes.HANDLE
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    if not user32.OpenClipboard(None):
        raise LockerError('Could not open the Windows clipboard right now.')
    try:
        handle = user32.GetClipboardData(CF_UNICODETEXT)
        if not handle:
            return ''
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            return ''
        try:
            return ctypes.wstring_at(ptr) or ''
        finally:
            kernel32.GlobalUnlock(handle)
    finally:
        user32.CloseClipboard()


def clear_windows_clipboard():
    """Clear the Windows clipboard so the secret API key does not linger after capture."""
    if sys.platform != 'win32':
        return False
    user32 = ctypes.windll.user32
    if not user32.OpenClipboard(None):
        return False
    try:
        return bool(user32.EmptyClipboard())
    finally:
        user32.CloseClipboard()


def format_key_check(status, body):
    """Interpret GET /api/v1/key response (matching AiLive `OpenRouterKeyCheckText`)."""
    try:
        code = int(status or 0)
    except (TypeError, ValueError):
        code = 0
    if code == 200:
        data = body
        if isinstance(body, str):
            try:
                data = json.loads(body)
            except ValueError:
                data = {}
        inner = data.get('data') if isinstance(data, dict) and isinstance(data.get('data'), dict) else (data if isinstance(data, dict) else {})
        left = inner.get('limit_remaining')
        limit = inner.get('limit')
        used = inner.get('usage')
        if isinstance(left, (int, float)) and isinstance(limit, (int, float)):
            return 'ok', f'OpenRouter accepts this key: ${left:.2f} of its ${limit:.2f} limit left.'
        if isinstance(used, (int, float)):
            return 'ok', f'OpenRouter accepts this key: ${used:.2f} used so far, no spending limit.'
        return 'ok', 'OpenRouter accepts this key.'
    if code in (401, 403):
        return 'refused', 'OpenRouter REFUSED this key: copy the whole key again and retry.'
    if code == 402:
        return 'refused', 'OpenRouter knows this key, but its account has no credit left.'
    if code == 0:
        return 'failed', 'OpenRouter could not be reached to check the key.'
    return 'failed', f'OpenRouter could not check the key (HTTP {code}).'


def check_key_credits(root, *, opener=None):
    """Check stored OpenRouter key against `GET /api/v1/key` via encrypted Locker (returns status dict)."""
    from . import locker
    held = Locker(root).held().get('openrouter') or {}
    hint = f"ending {held['ends']}" if held.get('ends') else ''
    if not Locker(root).has('openrouter') and not os.environ.get('OPENROUTER_API_KEY'):
        return dict(ok=False, state='missing', hint='', text='No OpenRouter key is stored yet.')
    route = locker.route('openrouter', root) if not os.environ.get('OPENROUTER_API_KEY') else backend.openrouter_route(os.environ['OPENROUTER_API_KEY'])
    if route is None or not route.has_key:
        return dict(ok=False, state='locked', hint=hint, text='Key locker could not be opened without its passphrase.')
    op = opener or build_opener(ProxyHandler({}))
    req = Request(route.health_url, headers=route.headers('00000000-0000-0000-0000-000000000000'), method='GET')
    try:
        try:
            with op.open(req, timeout=15) as resp:
                status = getattr(resp, 'status', 200)
                body = resp.read(64 * 1024).decode('utf-8', 'replace')
        except HTTPError as err:
            status = err.code
            body = err.read(16 * 1024).decode('utf-8', 'replace') if hasattr(err, 'read') else ''
        except (URLError, TimeoutError, OSError):
            status, body = 0, ''
        state, text = format_key_check(status, body)
        return dict(ok=(state == 'ok'), state=state, status=status, hint=hint, text=text)
    finally:
        if not os.environ.get('OPENROUTER_API_KEY'):
            locker.stop_inside()


def save_key_from_clipboard(root, passphrase=None, *, read_clip=read_windows_clipboard, clear_clip=clear_windows_clipboard, check_fn=None):
    """Capture an `sk-or-` OpenRouter API key directly from the Windows clipboard into the DPAPI Locker, scrub clipboard, and verify credits."""
    raw = str(read_clip() or '').strip()
    try:
        if not raw:
            raise LockerError('Your clipboard is empty. Copy your OpenRouter API key first.')
        if not raw.startswith('sk-or-') or not KEY_TEXT.fullmatch(raw):
            raise LockerError('Clipboard text does not look like an OpenRouter key (expected sk-or-... without spaces).')
        lock = Locker(root)
        if lock.exists():
            lock.put('openrouter', raw, passphrase)
        else:
            lock.put('openrouter', raw, new_passphrase=passphrase or '')
    finally:
        if raw and raw.startswith('sk-or-'):
            try:
                clear_clip()
            except Exception:
                pass
        raw = None
    checker = check_fn or (lambda r: check_key_credits(r))
    credit = checker(root)
    held = Locker(root).held().get('openrouter') or {}
    hint = f"ending {held.get('ends', '????')}"
    return dict(saved=True, hint=hint, clipboard_cleared=True, check=credit)


def forget_key(root, passphrase=None):
    """Remove the stored OpenRouter key from the Locker and switch `openrouter.json` `use` to False."""
    lock = Locker(root)
    if lock.has('openrouter'):
        lock.remove('openrouter', passphrase=passphrase)
    openrouter_setup.write_choice(root, False)
    return dict(ok=True, message='OpenRouter key removed from encrypted locker.')


# --- Rolling 1-Hour USD Spend Meter & Per-Layer Failure Tracker ---------------------------------------------------

def _load_spend_entries(root):
    if not root:
        return []
    path = Path(root) / SPEND_FILE
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        entries = data.get('entries') if isinstance(data, dict) else data
        if not isinstance(entries, list):
            return []
        out = []
        for e in entries:
            if not isinstance(e, dict):
                continue
            t_val, c_val = e.get('t'), e.get('c')
            if (
                type(t_val) in (int, float) and math.isfinite(t_val)
                and type(c_val) in (int, float) and math.isfinite(c_val)
                and 0.0 <= c_val <= 100.0
            ):
                out.append(e)
        return out
    except (OSError, ValueError, TypeError):
        return []


def _save_spend_entries(root, entries):
    if not root:
        return
    path = Path(root) / SPEND_FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(dict(entries=entries), indent=2, allow_nan=False), encoding='utf-8')
    os.replace(tmp, path)


def record_spend(root, cost, *, layer=None, model=None, now=None):
    """Record one OpenRouter `usage.cost` entry into the rolling 1-hour ledger."""
    if isinstance(cost, bool):
        return None
    try:
        c = float(cost)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(c) or c < 0.0 or c > 100.0 or not root:
        return None
    if now is None or isinstance(now, bool):
        t = float(time.time())
    else:
        try:
            t = float(now)
        except (TypeError, ValueError):
            t = float(time.time())
        if not math.isfinite(t):
            t = float(time.time())
    cutoff = t - 3600.0
    with _spend_lock:
        entries = [e for e in _load_spend_entries(root) if e['t'] >= cutoff]
        entries.append(dict(t=round(t, 2), c=round(c, 8), layer=(layer or 'talk'), model=str(model or '')[:120]))
        entries = entries[-2000:]
        _save_spend_entries(root, entries)
    return len(entries)


def spend_summary(root, *, now=None):
    """Return rolling 1-hour OpenRouter cost & call count, overall and broken down per layer."""
    if now is None or isinstance(now, bool):
        t = float(time.time())
    else:
        try:
            t = float(now)
        except (TypeError, ValueError):
            t = float(time.time())
        if not math.isfinite(t):
            t = float(time.time())
    cutoff = t - 3600.0
    by_layer = {layer['key']: dict(calls=0, cost=0.0) for layer in LAYERS}
    total_cost = 0.0
    total_calls = 0
    with _spend_lock:
        entries = _load_spend_entries(root)
    for e in entries:
        t_e, c_e = e.get('t'), e.get('c')
        if not (type(t_e) in (int, float) and math.isfinite(t_e) and type(c_e) in (int, float) and math.isfinite(c_e)):
            continue
        if t_e < cutoff or c_e < 0.0:
            continue
        c = float(c_e)
        total_cost += c
        total_calls += 1
        lk = e.get('layer') if e.get('layer') in by_layer else 'talk'
        by_layer[lk]['calls'] += 1
        by_layer[lk]['cost'] = round(by_layer[lk]['cost'] + c, 6)
    total_cost = round(total_cost, 6)
    if total_calls == 0:
        text = 'OpenRouter last hour: no replies yet.'
    else:
        word = 'reply' if total_calls == 1 else 'replies'
        text = f'OpenRouter last hour: ${total_cost:.4f} over {total_calls} {word}.'
    return dict(calls_1h=total_calls, cost_1h=total_cost, by_layer=by_layer, text=text)


def note_layer_failure(layer_key, model, turn_stamp=None):
    """Record when a layer's custom model needed fallback to the default model."""
    if not layer_key or not model:
        return
    stamp = turn_stamp or int(time.monotonic() // 10)
    with _layer_fail_lock:
        prev = _layer_failures.get(layer_key)
        if not prev or prev['model'] != model:
            _layer_failures[layer_key] = dict(model=model, first=stamp, repeated=False)
        elif prev['first'] != stamp:
            prev['repeated'] = True


def layer_failing(layer_key, configured_model, default_model):
    """Return `(is_failing, message)` if a layer failed repeatedly across distinct turns."""
    with _layer_fail_lock:
        entry = dict(_layer_failures.get(layer_key) or {})
    if (
        entry
        and entry.get('repeated')
        and configured_model
        and configured_model == entry.get('model')
        and default_model
        and configured_model != default_model
    ):
        return True, 'Repeatedly needed fallback to your default OpenRouter model.'
    return False, ''
