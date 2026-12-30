"""Personal-purse merchant selling and buying (F3, 2026-11-24).

Decided 2026-11-23: the companion browses a merchant, sells spare gear, or buys supplies ONLY when
asked by the player (via the 'shop' intent targeting a merchant, or the conversation row when beside one),
never silently when the player opens a store.

In Free Mode, every transaction uses the companion's own credit purse (netstatus.store.credits) via
coopuse <merchant_id> -> coopoffer 1 -> coopsell <tpl> / coopbuy <tpl> -> closescreen. Code enforces
protected-item rules before any item is shown as sellable and strips raw blueprint resrefs from prompts.
"""
import math
import re
import time

OPEN_TIMEOUT = 14.0
STEP_TIMEOUT = 35.0
GIFT_PROTECT_SECONDS = 30 * 60      # items handed by the player within 30 play-minutes are never sold
MIN_HEAL_KEEP = 4                   # medpacs/repair kits under 5 stacks are never sold; above that, keep >= 4

RULE = (
    '- shop: ONLY when your partner asks you to browse, buy from, or sell spare gear to a merchant ("target_id" is '
    'the merchant\'s id under "nearby", "skill" is null), walk over to open their store with your own credits. Never '
    'use shop unasked, and never invent prices or stock before the store opens: say only that you are going to look '
    'over what they have.\n'
)

TRADE_TALK_LABEL = "[Browse this merchant's stock]"
TRADE_TALK_SAID = 'See what that merchant has for sale, and sell off any spare gear you do not need.'

TRADE_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['sell', 'buy', 'shortfall_item', 'why'],
    properties=dict(
        sell=dict(
            type='array',
            maxItems=8,
            items=dict(type='string', maxLength=32),
            description='Item codes from WHAT YOU CAN SELL that you choose to sell (repeat a code to sell more than one from a stack).',
        ),
        buy=dict(
            type='array',
            maxItems=6,
            items=dict(type='string', maxLength=32),
            description='Item codes from MERCHANT STOCK that you choose to buy with your own credits.',
        ),
        shortfall_item=dict(
            type=['string', 'null'],
            maxLength=80,
            description='Plain name of one item in MERCHANT STOCK you wanted but lacked the credits for, or null.',
        ),
        why=dict(
            type='string',
            maxLength=240,
            description='One or two short sentences in your own voice aloud to your partner about what you sold or '
                        'bought (and any item you were short of credits for), with no raw item codes.',
        ),
    ),
)

_RAW_RESREF = re.compile(r'^[a-z0-9]+_[a-z0-9_]+$')

# Standard KotOR 1 merchant stock templates so Wave 1 resolves localized names cleanly even before Wave 2's
# read-only coopstore command is present. Any unknown template still matching _RAW_RESREF is omitted from prompts.
KNOWN_K1_ITEMS = {
    'g_i_medeqpmnt01': 'Medpac',
    'g_i_medeqpmnt02': 'Advanced Medpac',
    'g_i_medeqpmnt03': 'Life Support Pack',
    'g_i_medeqpmnt04': 'Antidote Kit',
    'g_i_drdrepeqp001': 'Repair Kit',
    'g_i_drdrepeqp002': 'Advanced Repair Kit',
    'g_i_drdrepeqp003': 'Construction Kit',
    'g_i_progspike01': 'Computer Spike',
    'g_i_secspike01': 'Security Spike',
    'g_i_secspike02': 'Security Spike Tunneler',
    'g_i_adrnaline001': 'Adrenal Strength',
    'g_i_adrnaline002': 'Adrenal Alacrity',
    'g_i_adrnaline003': 'Adrenal Stamina',
    'g_i_adrnaline004': 'Hyper-adrenal Strength',
    'g_i_adrnaline005': 'Hyper-adrenal Alacrity',
    'g_i_adrnaline006': 'Hyper-adrenal Stamina',
    'g_i_cmbtshot001': 'Battle Stimulant',
    'g_i_cmbtshot002': 'Hyper-battle Stimulant',
    'g_i_cmbtshot003': 'Echani Battle Stimulant',
    'g_i_frarmbnds01': 'Energy Shield',
    'g_i_frarmbnds02': 'Sith Energy Shield',
    'g_i_frarmbnds03': 'Arkanian Energy Shield',
    'g_i_frarmbnds04': 'Echani Shield',
    'g_i_frarmbnds05': 'Mandalorian Melee Shield',
    'g_i_frarmbnds06': 'Mandalorian Power Shield',
    'g_i_frarmbnds07': 'Echani Dueling Shield',
    'g_i_frarmbnds08': "Yusanis' Dueling Shield",
    'g_i_frarmbnds09': 'Verpine Prototype Shield',
    'g_i_belt001': 'Cardio-Regulator',
    'g_i_belt009': "Calrissian's Utility Belt",
    'g_i_belt010': 'Stealth Field Generator',
    'g_i_belt011': 'Adrenaline Stimulator',
    'g_i_upgrade001': 'Scope',
    'g_i_upgrade002': 'Improved Energy Cell',
    'g_i_upgrade003': 'Beam Splitter',
    'g_i_upgrade004': 'Hair Trigger',
    'g_i_upgrade005': 'Armor Reinforcement',
    'g_i_upgrade006': 'Mesh Underlay',
    'g_i_upgrade007': 'Vibration Cell',
    'g_i_upgrade008': 'Durasteel Bonding Alloy',
    'g_i_upgrade009': 'Energy Projector',
    'g_w_fraggren01': 'Frag Grenade',
    'g_w_stungren01': 'Concussion Grenade',
    'g_w_iongren01': 'Ion Grenade',
    'g_w_sonicgren01': 'Sonic Grenade',
    'g_w_adhsvgren001': 'Adhesive Grenade',
    'g_w_cryobgren001': 'CryoBan Grenade',
    'g_w_firegren001': 'Plasma Grenade',
    'g_w_thermldet01': 'Thermal Detonator',
    'g_w_blstrpstl001': 'Blaster Pistol',
    'g_w_blstrpstl002': 'Mandalorian Blaster',
    'g_w_blstrpstl003': 'Arkanian Pistol',
    'g_w_blstrpstl004': 'Zabrak Blaster Pistol',
    'g_w_blstrpstl005': "Bendak's Blaster",
    'g_w_blstrpstl006': "Bendak's Blaster",
    'g_w_hvyblstr01': 'Heavy Blaster',
    'g_w_ionblstr01': 'Ion Blaster',
    'g_w_dsrptpstl001': 'Disruptor Pistol',
    'g_w_sonicpstl01': 'Sonic Pistol',
    'g_w_blstrrfl001': 'Blaster Rifle',
    'g_w_blstrrfl002': 'Sith Sniper Rifle',
    'g_w_blstrrfl003': 'Mandalorian Assault Rifle',
    'g_w_blstrrfl004': 'Zabrak Battle Cannon',
    'g_w_blstrrfl005': "Jurgan Kalta's Assault Rifle",
    'g_w_rptnblstr01': 'Light Repeating Blaster',
    'g_w_shortswrd01': 'Short Sword',
    'g_w_lngswrd01': 'Long Sword',
    'g_w_vbroshort01': 'Vibroblade',
    'g_w_vbroshort04': "Sanasiki's Blade",
    'g_w_vbroswrd01': 'Vibrosword',
    'g_w_dblswrd001': 'Double-Bladed Sword',
    'g_w_vbrdblswd01': 'Vibro Double-Blade',
    'g_a_class4001': 'Combat Suit',
    'g_a_class4002': 'Zabrak Combat Suit',
    'g_a_class5001': 'Heavy Combat Suit',
    'g_a_class6001': 'Military Suit',
    'g_a_class7001': 'Light Battle Armor',
    'g_a_class8001': 'Battle Armor',
    'g_a_class8005': "Calo Nord's Battle Armor",
    'g_i_pazcard_001': 'Pazaak Card +1',
    'g_i_pazcard_002': 'Pazaak Card +2',
    'g_i_pazcard_003': 'Pazaak Card +3',
    'g_i_pazcard_004': 'Pazaak Card +4',
    'g_i_pazcard_005': 'Pazaak Card +5',
    'g_i_pazcard_006': 'Pazaak Card +6',
    'g_i_pazcard_007': 'Pazaak Card -1',
    'g_i_pazcard_008': 'Pazaak Card -2',
    'g_i_pazcard_009': 'Pazaak Card -3',
    'g_i_pazcard_010': 'Pazaak Card -4',
    'g_i_pazcard_011': 'Pazaak Card -5',
    'g_i_pazcard_012': 'Pazaak Card -6',
    'g_i_pazcard_013': 'Pazaak Card +/-1',
    'g_i_pazcard_014': 'Pazaak Card +/-2',
    'g_i_pazcard_015': 'Pazaak Card +/-3',
    'g_i_pazcard_016': 'Pazaak Card +/-4',
    'g_i_pazcard_017': 'Pazaak Card +/-5',
    'g_i_pazcard_018': 'Pazaak Card +/-6',
}

_DISCIPLINE_HINT = {
    'pistol': ('pistol', 'blaster', 'blstrpstl', 'hvyblstr'),
    'rifle': ('rifle', 'carbine', 'bowcaster', 'blstrrfl', 'rptnblstr'),
    'blade': ('sword', 'vibroblade', 'vibrosword', 'blade', 'shortswrd', 'lngswrd', 'vbro'),
    'two_blades': ('sword', 'vibroblade', 'vibrosword', 'double-blade', 'dblswrd', 'vbrdblswd'),
    'lightsaber': ('lightsaber', 'lghtsbr', 'dsbr'),
}


def clean_label(name):
    text = ' '.join(str(name or '').split())
    if not text or _RAW_RESREF.fullmatch(text.lower()):
        return ''
    return text


def nearby_merchant(context, host_state=None):
    """If the host area has a Store object near a visible non-hostile creature in context['nearby'], return that
    creature dict; otherwise None."""
    if not isinstance(context, dict) or context.get('fighting'):
        return None
    host_nearby = (host_state or {}).get('nearby') or ()
    stores = [o for o in host_nearby if isinstance(o, dict) and o.get('type') == 'store' and o.get('pos')]
    if not stores:
        return None
    party_names = set(context.get('party_with_you') or ()) | {
        (context.get('leader') or {}).get('name'),
        (context.get('own') or {}).get('name'),
    }
    best, best_dist = None, 12.0
    for obj in context.get('nearby') or ():
        if (not isinstance(obj, dict) or obj.get('type', 'creature') != 'creature' or obj.get('dead')
                or obj.get('hostile') or obj.get('name') in party_names or not obj.get('pos')):
            continue
        d = min(math.dist(obj['pos'][:2], st['pos'][:2]) for st in stores)
        if d < best_dist:
            best, best_dist = obj, d
    return best


def _recently_gifted_names_and_tpls(profile, record=None, now_played=0, handed_tpl=None, handed_recent=False):
    protected_names = set()
    protected_tpls = set()
    if handed_recent and handed_tpl:
        protected_tpls.add(str(handed_tpl).strip().lower())
    actor = str((profile or {}).get('name') or '').strip()
    if record is not None:
        try:
            prefix = f'The player handed {actor} ' if actor else 'The player handed '
            for entry in record.select(kinds=('noted',), limit=30):
                if int(now_played or 0) - int(entry.get('played') or 0) > GIFT_PROTECT_SECONDS:
                    continue
                txt = str(entry.get('text') or '')
                if txt.startswith(prefix) and txt.endswith('.'):
                    what = txt[len(prefix):-1].strip().lower()
                    if what:
                        protected_names.add(what)
        except Exception:
            pass
    return protected_names, protected_tpls


def _is_heal_or_repair_kit(item):
    use = str(item.get('use') or '').lower()
    tpl = str(item.get('tpl') or '').lower()
    name = str(item.get('name') or '').lower()
    return use == 'heal' or 'medeqpmnt' in tpl or 'drdrepeqp' in tpl or 'medpac' in name or 'repair kit' in name


def _matches_discipline(item, arms_kind):
    if not arms_kind:
        return False
    slots = item.get('slots') or ()
    if 4 not in slots and '4' not in [str(s) for s in slots]:
        # If slots metadata isn't present on bag entry, fall back to template/name weapon check
        tpl_name = (str(item.get('tpl') or '') + ' ' + str(item.get('name') or '')).lower()
        return any(tok in tpl_name for tok in _DISCIPLINE_HINT.get(arms_kind, ()))
    tpl_name = (str(item.get('tpl') or '') + ' ' + str(item.get('name') or '')).lower()
    return any(tok in tpl_name for tok in _DISCIPLINE_HINT.get(arms_kind, ()))


def sellable_items(gear, profile, *, record=None, now_played=0, handed_tpl=None, handed_recent=False, store_sellable=None):
    """Return protected-filtered list of dict(tpl, name, sell_count, price) from gear['bag'].

    Never includes:
      - Equipped items (gear['slots'] are never touched)
      - Plot or non-sellable items
      - Medpacs / repair kits under 5 stacks (above 4, keeps at least 4)
      - Best weapon matching their discipline when none is currently equipped in main hand
      - Items gifted by the player within the last 30 minutes of play
      - Unnamed / raw-resref items
    """
    if not isinstance(gear, dict):
        return []
    gifted_names, gifted_tpls = _recently_gifted_names_and_tpls(
        profile, record=record, now_played=now_played, handed_tpl=handed_tpl, handed_recent=handed_recent)

    arms_kind = ((profile or {}).get('discipline') or {}).get('arms') or ''
    main_worn = next((s.get('item') for s in (gear.get('slots') or ())
                      if isinstance(s, dict) and s.get('slot') == 4 and s.get('item')), None)
    has_equipped_disc = bool(main_worn and _matches_discipline(main_worn, arms_kind))

    bag = [i for i in (gear.get('bag') or ()) if isinstance(i, dict) and i.get('tpl')]
    protected_disc_tpl = None
    if arms_kind and not has_equipped_disc:
        disc_candidates = [i for i in bag if _matches_discipline(i, arms_kind)]
        if disc_candidates:
            # Protect the highest-numbered / last-listed discipline weapon in the bag
            best = max(disc_candidates, key=lambda x: str(x.get('tpl') or '').lower())
            protected_disc_tpl = str(best['tpl']).strip().lower()

    host_sell_map = None
    if isinstance(store_sellable, list):
        host_sell_map = {}
        for entry in store_sellable:
            if isinstance(entry, dict) and entry.get('tpl'):
                key = str(entry['tpl']).strip().lower()
                host_sell_map[key] = dict(
                    price=entry.get('price'),
                    name=clean_label(entry.get('name')),
                    stack=int(entry.get('stack') or 1),
                )

    out = []
    protected_one_used = False
    for item in bag:
        tpl = str(item['tpl']).strip().lower()
        if item.get('plot') or item.get('droppable') is False:
            continue
        if host_sell_map is not None and tpl not in host_sell_map:
            continue
        name = (clean_label(item.get('name'))
                or ((host_sell_map or {}).get(tpl) or {}).get('name')
                or KNOWN_K1_ITEMS.get(tpl, ''))
        if not name:
            continue
        if tpl in gifted_tpls or name.lower() in gifted_names:
            continue
        stack = max(1, int(item.get('stack') or 1))
        if _is_heal_or_repair_kit(item):
            if stack < 5:
                continue
            sell_count = stack - MIN_HEAL_KEEP
        elif protected_disc_tpl and tpl == protected_disc_tpl and not protected_one_used:
            protected_one_used = True
            sell_count = stack - 1
        else:
            sell_count = stack
        if sell_count <= 0:
            continue
        price = item.get('sell_price')
        if price is None and host_sell_map and tpl in host_sell_map:
            price = host_sell_map[tpl].get('price')
        out.append(dict(tpl=tpl, name=name, count=sell_count, price=int(price) if type(price) is int else None))
    return out


def stock_items(store_state, *, known_names=None):
    """Parse store stock into [dict(tpl, name, price, stack)], omitting any entry whose name would be a raw resref."""
    names = {str(k).lower(): clean_label(v) for k, v in (known_names or {}).items() if clean_label(v)}
    out = []
    seen = {}
    raw_stock = (store_state or {}).get('stock') or ()
    for entry in raw_stock:
        if isinstance(entry, dict):
            tpl = str(entry.get('tpl') or entry.get('resref') or '').strip().lower()
            price = entry.get('price')
            stack = int(entry.get('stack') or 1)
            explicit_name = clean_label(entry.get('name'))
            desc = ' '.join(str(entry.get('description') or '').split())[:120]
            use = str(entry.get('use') or '').strip().lower()
        elif isinstance(entry, str) and '@' in entry:
            resref, _, ptxt = entry.rpartition('@')
            tpl = resref.strip().lower()
            price = int(ptxt) if ptxt.isdigit() else None
            stack = 99
            explicit_name = ''
            desc = ''
            use = ''
        else:
            continue
        if not tpl or type(price) is not int or price < 0:
            continue
        name = explicit_name or names.get(tpl) or KNOWN_K1_ITEMS.get(tpl, '')
        if not name:
            continue
        if tpl in seen:
            seen[tpl]['stack'] = min(99, seen[tpl]['stack'] + max(1, stack))
            continue
        row = dict(tpl=tpl, name=name, price=price, stack=max(1, stack))
        if use in ('heal', 'guard', 'attack'):
            row['use'] = use
        if desc and not _RAW_RESREF.fullmatch(desc.lower()):
            row['description'] = desc
        seen[tpl] = row
        out.append(row)
    return out


def trade_messages(briefing_text, can_do_text, credits, stock, sellable, *, asked='', recent=()):
    """Prompt messages for choosing what to sell and buy at an open merchant."""
    # Map each item to a short clean code (s1, s2 / b1, b2) so not even valid blueprint resrefs appear in the prompt!
    sell_code_map = {f's{i + 1}': row for i, row in enumerate(sellable[:20])}
    buy_code_map = {f'b{i + 1}': row for i, row in enumerate(stock[:30])}
    system = (
        'You have opened a merchant\'s store using your own personal credit purse. Decide as yourself — from what '
        'you fight with, what supplies you actually need on the road, and what your partner just asked of you — '
        'which spare items to sell (if any) and what to buy (if any). Buying or selling nothing (empty lists) is '
        'always allowed.\n'
        + (can_do_text + '\n\n' if can_do_text else '')
        + 'In "sell", give codes from WHAT YOU CAN SELL (such as "s1"; repeat a code to sell more than one from a '
        'stack). In "buy", give codes from MERCHANT STOCK (such as "b1") that your credits (plus anything you sell) '
        'can cover. If there is something in MERCHANT STOCK you genuinely want but lack the credits for, put its '
        'plain item name in "shortfall_item" (otherwise null). "why" is one or two short sentences in your own '
        'voice aloud to your partner about what you traded or what you were short on credits for — never say '
        'codes like s1 or b1 aloud.\n\n'
        + briefing_text
        + '\n\nWHAT HAS HAPPENED LATELY\n' + ('\n'.join('- ' + x for x in recent) or '- Nothing of note.')
        + ('\n\nWHAT YOUR PARTNER ASKED\n- ' + asked if asked else '')
    )
    sell_lines = [
        f"- {code}: {row['name']}" + (f" (up to {row['count']})" if row['count'] > 1 else '')
        + (f" — sells for {row['price']} credits each" if row.get('price') is not None else '')
        for code, row in sell_code_map.items()
    ]
    use_words = dict(heal='heals wounds', guard='protective/stimulant', attack='thrown explosive')
    buy_lines = [
        f"- {code}: {row['name']} — {row['price']} credits"
        + (f" [{use_words[row['use']]}]" if row.get('use') in use_words else '')
        + (f" ({row['description'][:90]})" if row.get('description') else '')
        for code, row in buy_code_map.items()
    ]
    user = (
        f'YOUR PERSONAL CREDITS: {int(credits)}\n\n'
        'WHAT YOU CAN SELL\n' + ('\n'.join(sell_lines) or '- Nothing spare to sell.')
        + '\n\nMERCHANT STOCK\n' + ('\n'.join(buy_lines) or '- Nothing listed.')
    )
    return [dict(role='system', content=system), dict(role='user', content=user)], sell_code_map, buy_code_map


def check_trade(value):
    if (not isinstance(value, dict) or not isinstance(value.get('sell'), list)
            or not isinstance(value.get('buy'), list) or not isinstance(value.get('why'), str)):
        raise ValueError('No trade decision.')
    sell = [str(x).strip() for x in value['sell'][:8] if isinstance(x, str) and x.strip()]
    buy = [str(x).strip() for x in value['buy'][:6] if isinstance(x, str) and x.strip()]
    short = value.get('shortfall_item')
    short = clean_label(short)[:80] if isinstance(short, str) else None
    return dict(sell=sell, buy=buy, shortfall_item=short or None, why=' '.join(value['why'].split())[:240])


def resolve_picks(picked, sell_code_map, buy_code_map, credits):
    """Resolve model codes (or exact templates/names) against sell_code_map & buy_code_map and check purse math.
    Returns dict(sells=[dict(tpl, name, price)], buys=[dict(tpl, name, price)], shortfall_item, why)."""
    sell_rem = {code: row['count'] for code, row in sell_code_map.items()}
    by_sell_tpl = {row['tpl']: code for code, row in sell_code_map.items()}
    sells = []
    for raw in (picked or {}).get('sell') or ():
        key = str(raw).strip().lower()
        code = key if key in sell_code_map else by_sell_tpl.get(key)
        if code and sell_rem.get(code, 0) > 0:
            sell_rem[code] -= 1
            sells.append(dict(sell_code_map[code]))

    buy_rem = {code: row['stack'] for code, row in buy_code_map.items()}
    by_buy_tpl = {row['tpl']: code for code, row in buy_code_map.items()}
    # If all sell prices are known up front, enforce exact upper bound now; otherwise live credits are re-checked
    # before each coopbuy after coopsell completes!
    all_sell_priced = all(s.get('price') is not None for s in sells)
    budget = int(credits) + (sum(int(s['price']) for s in sells) if all_sell_priced else 0)
    buys = []
    for raw in (picked or {}).get('buy') or ():
        key = str(raw).strip().lower()
        code = key if key in buy_code_map else by_buy_tpl.get(key)
        if not code or buy_rem.get(code, 0) <= 0:
            continue
        row = buy_code_map[code]
        if (not sells or all_sell_priced) and row['price'] > budget:
            continue
        if not sells or all_sell_priced:
            budget -= row['price']
        buy_rem[code] -= 1
        buys.append(dict(row))
    return dict(sells=sells, buys=buys, shortfall_item=(picked or {}).get('shortfall_item'),
                why=(picked or {}).get('why') or '')


def outcome_record(actor_name, sold, bought, credits_before, credits_after):
    """Exact factual record line from completed host store transactions."""
    parts = []
    if sold:
        parts.append('sold ' + ', '.join(sold))
    if bought:
        parts.append('bought ' + ', '.join(bought))
    delta = int(credits_after) - int(credits_before)
    sign = f'+{delta}' if delta >= 0 else str(delta)
    return f"{actor_name} {' and '.join(parts)} ({credits_after} credits left, {sign})."


def watch(controller, context, now):
    """Advance an active player-initiated merchant session without growing controller.py."""
    session = getattr(controller, 'trade_session', None)
    opening = getattr(controller.bridge, 'store_opening', None)
    if opening and session is None:
        controller.bridge.store_opening = None
        session = controller.trade_session = dict(
            phase='opening', target_id=opening['target_id'], name=opening['name'],
            since=opening['since'], far=opening.get('far') or 0, last_poll=0.0,
            asked=opening.get('asked') or '', offered=False, epoch=controller.epoch,
        )
    if not session:
        return
    if context.get('fighting') or controller.state.get('mode') == 'off':
        try:
            controller.bridge.store_close()
        except Exception:
            pass
        controller.trade_session = None
        return

    def finish_step(worked, words, tell_chat=False):
        step = controller.step
        if (step and step.get('outcome') is None and step['intent'].get('kind') == 'shop'
                and step['intent'].get('target_id') == session['target_id']):
            step['outcome'] = (worked, words)
        elif tell_chat:
            controller.attempt_line = 'You ' + words + '.'

    if session['phase'] == 'opening':
        if now - session['last_poll'] < 0.35:
            return
        session['last_poll'] = now
        st = controller.bridge.store_state()
        if not st.get('open'):
            offer = st.get('offer') or {}
            if offer.get('kind') == 1 and not session.get('offered'):
                if controller.bridge.accept_store_offer():
                    session['offered'] = True
                    return
            if now - session['since'] > OPEN_TIMEOUT + session['far']:
                controller.trade_session = None
                words = 'went over to ' + session['name'] + ', and they had no store open to trade'
                controller._set(last_action='They ' + words + '.')
                finish_step(False, words, tell_chat=True)
            return

        gear = controller.bridge.gear() or controller.state.get('gear') or {}
        profile = controller.profile.snapshot()
        rec = None
        try:
            rec = controller._memory()
        except Exception:
            rec = None
        handed_recent = bool(controller.handed_at and (now - controller.handed_at) < GIFT_PROTECT_SECONDS)
        sellable = sellable_items(
            gear, profile, record=rec,
            now_played=int(profile.get('played') or (rec.last_played if rec else 0) or 0),
            handed_tpl=getattr(controller, 'handed_tpl', None), handed_recent=handed_recent,
            store_sellable=st.get('sellable_items'),
        )
        known_names = dict(getattr(controller, 'item_names', None) or {})
        for it in (controller.state.get('host_items') or ()):
            if isinstance(it, dict) and it.get('tpl') and it.get('name'):
                known_names[str(it['tpl']).lower()] = it['name']
        for it in (gear.get('bag') or ()):
            if isinstance(it, dict) and it.get('tpl') and it.get('name'):
                known_names[str(it['tpl']).lower()] = it['name']
        stock = stock_items(st, known_names=known_names)
        credits = int(st.get('credits') or 0)

        if not stock and not sellable:
            controller.bridge.store_close()
            controller.trade_session = None
            words = 'checked ' + session['name'] + "'s stock, and saw nothing to buy or spare to sell"
            controller._set(last_action='They ' + words + '.')
            finish_step(False, words, tell_chat=True)
            return

        if controller.state.get('mode') != 'player2' or not profile.get('game_client_id'):
            controller.bridge.store_close()
            controller.trade_session = None
            finish_step(False, 'closed the store without trading')
            return
        client = controller.client_factory(profile['game_client_id'])
        if not hasattr(client, 'choose_trade'):
            controller.bridge.store_close()
            controller.trade_session = None
            finish_step(False, 'closed the store without trading')
            return

        recent = []
        if rec is not None:
            try:
                recent = [e['text'] for e in reversed(rec.select(kinds=('fight', 'conversation', 'noted'), limit=5))]
            except Exception:
                pass
        future = controller.life_executor.submit(
            client.choose_trade, profile, credits, stock, sellable,
            asked=session.get('asked') or '', recent=recent, own=context.get('own_sheet'))
        session.update(
            phase='choosing', future=future, credits_before=credits,
            stock=stock, sellable=sellable, whose=profile['name'],
        )
        controller._set(last_action='Looking over ' + session['name'] + "'s wares (" + str(credits) + ' credits).')
        return

    if session['phase'] == 'choosing':
        future = session['future']
        if not future.done():
            return
        controller.trade_session = None
        try:
            plan = future.result()
            if session['epoch'] != controller.epoch or controller.profile.snapshot()['name'] != session['whose']:
                raise ValueError('the game stands elsewhere now')
        except Exception as error:
            controller.bridge.store_close()
            controller._set(last_action='Store trade skipped: ' + str(error)[:120])
            finish_step(False, 'left the store without trading')
            return

        sold_names, bought_names = [], []
        for s_item in plan.get('sells') or ():
            if controller.bridge.store_sell(s_item['tpl']):
                sold_names.append(s_item['name'])
        for b_item in plan.get('buys') or ():
            live_credits = int((controller.bridge.store_state() or {}).get('credits') or 0)
            if live_credits < b_item['price']:
                continue
            if controller.bridge.store_buy(b_item['tpl']):
                bought_names.append(b_item['name'])

        credits_after = int((controller.bridge.store_state() or {}).get('credits') or session['credits_before'])
        controller.bridge.store_close()
        controller.gear_tick_seen = None

        actor = session['whose']
        why = (plan.get('why') or '').strip()
        if sold_names or bought_names:
            rec_line = outcome_record(actor, sold_names, bought_names, session['credits_before'], credits_after)
            try:
                controller._memory().append('noted', rec_line, how='saw', module=context.get('module') or '')
            except Exception as error:
                controller._set(memory='Memory could not be written: ' + str(error)[:160])
            controller._set(error='', last_action=rec_line)
            finish_step(True, rec_line[len(actor) + 1:].rstrip('.'))
            if why and hasattr(controller.bridge.guest, 'cmd') and not controller.step:
                controller._say(why)
        else:
            short = plan.get('shortfall_item')
            words = ('looked over ' + session['name'] + "'s stock (" + str(credits_after) + ' credits)'
                     + (', wanting ' + short + ' without enough credits for it' if short else ', and bought nothing'))
            try:
                controller._memory().append('noted', actor + ' ' + words + '.', how='saw',
                                            module=context.get('module') or '')
            except Exception:
                pass
            controller._set(last_action='They ' + words + '.')
            finish_step(True, words)
            if why and hasattr(controller.bridge.guest, 'cmd') and not controller.step:
                controller._say(why)
