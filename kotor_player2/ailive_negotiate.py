"""D&D Negotiation Tables & Bounded KotOR `ModMenuScreen` Bargaining UI (`AILIVE-2`).

Ported from `KennyG1990/x4_AiLive` (`aic_negotiate.lua`):
- Deterministic `compute_npc_tolerance` floor & patience budget driven by traits
  (`duty`, `greed`, `suspicion`), player relation (`trust`, `fear`), and `ToneRead`.
- Validates offered credits and catalog items strictly against real player inventory/wallet.
- Renders into KotOR `ModMenuScreen` (`button <= 24`, `title <= 40`, `text <= 2000` wrapped
  at `44` chars, `rows` count `1..5` each `<= 64` chars, verified by `settings_page._validate_spec`).
"""
from __future__ import annotations

from collections import Counter
import math
import time

from . import ailive_cards as cards_mod
from . import ailive_decisions as dec_mod
from . import settings_page

DEFAULT_ITEM_VALUES: dict[str, int] = {
    'g_i_medeqpmnt01': 40,
    'g_i_medeqpmnt02': 120,
    'g_i_medeqpmnt03': 150,
    'g_i_medeqpmnt04': 49,
    'g_w_iongren01': 110,
    'g_w_fraggren01': 95,
    'g_w_sbrcrstl01': 90,
    'g_w_sbrcrstl02': 450,
    'g_i_progspike01': 140,
    'g_i_secspike01': 140,
}


def _parse_nonneg_int(val, *, max_val: int = 10_000_000) -> int | None:
    if val is None or val == '':
        return 0
    if isinstance(val, bool):
        return None
    if isinstance(val, float) and not math.isfinite(val):
        return None
    try:
        parsed = int(val)
    except (TypeError, ValueError, OverflowError):
        return None
    return parsed if 0 <= parsed <= max_val else None


def compute_npc_tolerance(
    card: dict,
    player_name: str,
    ask_value: int,
    *,
    tone: dict | None = None,
) -> dict:
    """Calculate minimum acceptable value floor, opening fair ask, and starting patience."""
    parsed_ask = _parse_nonneg_int(ask_value)
    ask = max(20, parsed_ask if parsed_ask else 100)
    traits = (card or {}).get('traits') or {'duty': 5, 'suspicion': 5, 'greed': 5, 'nerve': 5}
    rel = cards_mod.get_player_relation(card, player_name)
    greed = int(traits.get('greed', 5))
    duty = int(traits.get('duty', 5))
    trust = int(rel.get('trust', 0))
    fear = int(rel.get('fear', 0))
    t = tone or {}

    floor_ratio = 0.72 + (greed - 5) * 0.03 + (duty - 5) * 0.015
    floor_ratio -= max(-0.18, min(0.18, trust / 500.0))
    if t.get('threat') and fear >= 25 and int(traits.get('nerve', 5)) <= 6:
        floor_ratio -= 0.08
    elif int(t.get('hostility') or 0) >= 35:
        floor_ratio += 0.14
    floor_ratio = max(0.50, min(1.25, floor_ratio))

    min_tol = max(10, int(round(ask * floor_ratio)))
    fair_val = max(min_tol, int(round(ask * (1.0 + max(0, greed - 5) * 0.04))))
    patience = 3 + (1 if trust >= 25 else 0) - (1 if int(t.get('hostility') or 0) >= 40 else 0)
    patience = max(2, min(5, patience))
    return {
        'ask_value': ask,
        'min_tolerance': min_tol,
        'fair_value': fair_val,
        'patience_start': patience,
    }


def evaluate_offer_for_npc(
    card: dict,
    offer_credits: int,
    offer_items: list[str] | tuple[str, ...] = (),
    *,
    ask_value: int,
    item_values: dict[str, int] | None = None,
    valid_catalog: set[str] | None = None,
    tone: dict | None = None,
    player_name: str = 'Traveller',
) -> dict:
    """Compute exact server-authoritative offer value against NPC tolerance band."""
    if (
        isinstance(offer_credits, (int, float))
        and not isinstance(offer_credits, bool)
        and math.isfinite(offer_credits)
        and offer_credits < 0
    ):
        return {'valid': False, 'reason': 'Offer credits cannot be negative.', 'offer_value': 0, 'min_tolerance': 0}
    credits_amt = _parse_nonneg_int(offer_credits)
    if credits_amt is None:
        return {'valid': False, 'reason': 'Offer credits must be a valid non-negative integer.', 'offer_value': 0, 'min_tolerance': 0}

    vals = dict(DEFAULT_ITEM_VALUES)
    if item_values:
        vals.update(item_values)

    item_total = 0
    for it in offer_items or ():
        tpl = str(it or '').strip()
        if not tpl:
            continue
        if valid_catalog is not None and tpl not in valid_catalog:
            return {'valid': False, 'reason': f"Item '{tpl}' does not exist in catalog.", 'offer_value': 0, 'min_tolerance': 0}
        item_total += int(vals.get(tpl, 50))

    total_offer = credits_amt + item_total
    band = compute_npc_tolerance(card, player_name, ask_value, tone=tone)
    min_tol = band['min_tolerance']
    fair = band['fair_value']
    ratio = total_offer / max(1, min_tol)
    if total_offer >= fair:
        verdict = 'accept'
    elif total_offer >= min_tol:
        verdict = 'acceptable'
    elif ratio >= 0.70:
        verdict = 'counter'
    else:
        verdict = 'insulting_low'
    return {
        'valid': True,
        'reason': '',
        'offer_credits': credits_amt,
        'item_value': item_total,
        'offer_value': total_offer,
        'ask_value': band['ask_value'],
        'min_tolerance': min_tol,
        'fair_value': fair,
        'fairness_pct': int(round((total_offer / max(1, band['ask_value'])) * 100)),
        'verdict': verdict,
    }


def start_negotiation_session(
    card: dict,
    player_name: str,
    *,
    topic: str = 'Tactical Terms & Access',
    ask_value: int = 200,
    base_offer: int = 120,
    now: float | None = None,
) -> dict:
    ts = float(time.time() if now is None else now)
    band = compute_npc_tolerance(card, player_name, ask_value)
    return {
        'npc_key': str(card.get('npc_key') or ''),
        'npc_name': str(card.get('name') or 'Arbiter'),
        'player_name': str(player_name or 'Traveller'),
        'topic': ' '.join(str(topic or 'Negotiation').split())[:48],
        'ask_value': band['ask_value'],
        'min_tolerance': band['min_tolerance'],
        'fair_value': band['fair_value'],
        'offer_value': max(0, int(base_offer or 0)),
        'round': 0,
        'patience': band['patience_start'],
        'max_patience': band['patience_start'],
        'status': 'open',
        'last_note': f"Opening terms: {band['ask_value']} cr asked.",
        'updated_at': round(ts, 2),
    }


def step_negotiation_round(
    session: dict,
    card: dict,
    *,
    offer_credits: int,
    offer_items: list[str] | tuple[str, ...] = (),
    speech: str = '',
    tone: dict | None = None,
    llm_choice: dict | None = None,
    player_credits: int = 0,
    player_inventory: set[str] | list[str] | tuple[str, ...] | None = None,
    valid_catalog: set[str] | None = None,
    item_values: dict[str, int] | None = None,
    now: float | None = None,
) -> dict:
    """Execute one negotiation round with real inventory/wallet verification & visible LLM receipts."""
    ts = float(time.time() if now is None else now)
    if session.get('status') != 'open':
        return {'ok': False, 'status': str(session.get('status') or 'closed'), 'reason': 'Negotiation session already closed.'}

    pname = str(session.get('player_name') or 'Traveller')
    tone = dict(tone) if isinstance(tone, dict) else dec_mod.read_player_tone(speech)

    offer_amt = _parse_nonneg_int(offer_credits)
    if offer_amt is None:
        reason = 'Offer credits must be a valid non-negative integer.'
        session['last_note'] = reason
        return {'ok': False, 'status': 'open', 'reason': reason, 'session': session}
    wallet_amt = _parse_nonneg_int(player_credits, max_val=1_000_000_000)
    if wallet_amt is None:
        wallet_amt = 0
    if offer_amt > wallet_amt:
        reason = f'Insufficient credits ({wallet_amt} cr held vs {offer_amt} cr offered).'
        session['last_note'] = reason
        return {'ok': False, 'status': 'open', 'reason': reason, 'session': session}

    if offer_items and player_inventory is not None:
        cleaned_offer = [str(x).strip() for x in offer_items if str(x).strip()]
        req_counts = Counter(cleaned_offer)
        if isinstance(player_inventory, (set, frozenset)):
            held_counts = Counter({str(x).strip(): 1 for x in player_inventory if str(x).strip()})
        else:
            held_counts = Counter(str(x).strip() for x in player_inventory if str(x).strip())
        missing = []
        for tpl, need in req_counts.items():
            have = held_counts.get(tpl, 0)
            if have < need:
                missing.append(f'{tpl} (need {need}, have {have})' if have > 0 else tpl)
        if missing:
            reason = f"Missing offered item(s) in inventory: {', '.join(missing[:3])}."
            session['last_note'] = reason
            return {'ok': False, 'status': 'open', 'reason': reason, 'session': session}

    ev = evaluate_offer_for_npc(
        card,
        offer_amt,
        offer_items,
        ask_value=int(session['ask_value']),
        item_values=item_values,
        valid_catalog=valid_catalog,
        tone=tone,
        player_name=pname,
    )
    if not ev['valid']:
        session['last_note'] = ev['reason']
        return {'ok': False, 'status': 'open', 'reason': ev['reason'], 'session': session}

    session['round'] = int(session.get('round') or 0) + 1
    session['offer_value'] = ev['offer_value']
    session['min_tolerance'] = ev['min_tolerance']
    session['fair_value'] = ev['fair_value']
    session['updated_at'] = round(ts, 2)

    rejected_receipt = None
    desired_action = 'accept_offer' if ev['offer_value'] >= ev['min_tolerance'] else 'counter_offer'
    if isinstance(llm_choice, dict) and llm_choice.get('action'):
        vres = dec_mod.validate_npc_decision(
            card,
            pname,
            {**llm_choice, 'offer_value': ev['offer_value']},
            {'npc': {'role': card.get('role'), 'faction_id': card.get('faction_id')}, 'negotiation': session, 'valid_catalog': valid_catalog},
            now=ts,
        )
        if not vres['ok']:
            rejected_receipt = vres['receipt']
            desired_action = 'counter_offer' if ev['offer_value'] < ev['min_tolerance'] else 'accept_offer'
        else:
            desired_action = vres['accepted_action']

    if tone.get('hostility', 0) >= 60 or desired_action == 'refuse_offer':
        session['patience'] = max(0, int(session['patience']) - 2)
    elif ev['verdict'] == 'insulting_low':
        session['patience'] = max(0, int(session['patience']) - 2)
    elif desired_action != 'accept_offer':
        session['patience'] = max(0, int(session['patience']) - 1)

    if session['patience'] <= 0 and desired_action != 'accept_offer':
        session['status'] = 'walked_away'
        session['last_note'] = f"{session['npc_name']} ended talks cleanly (patience exhausted)."
        cards_mod.update_player_relation(
            card, pname, trust_delta=-12,
            deed=f"Soured {session['topic']} talks",
            now=ts,
        )
        cards_mod.append_prose_memory(card, f"{pname} tested patience in {session['topic']} talks.", importance=0.65, now=ts)
        return {
            'ok': True,
            'status': 'walked_away',
            'verdict': 'walked_away',
            'rejected_receipt': rejected_receipt,
            'eval': ev,
            'session': session,
        }

    if desired_action == 'accept_offer' and ev['offer_value'] >= ev['min_tolerance']:
        session['status'] = 'agreed'
        session['last_note'] = f"Agreement reached at {ev['offer_value']} cr."
        cards_mod.update_player_relation(
            card, pname, trust_delta=8,
            deed=f"Closed {session['topic']} deal ({ev['offer_value']} cr)",
            now=ts,
        )
        cards_mod.append_prose_memory(card, f"Agreed to {session['topic']} terms with {pname} for {ev['offer_value']} cr.", importance=0.7, now=ts)
        return {
            'ok': True,
            'status': 'agreed',
            'verdict': 'accepted',
            'rejected_receipt': rejected_receipt,
            'eval': ev,
            'session': session,
        }

    # Counter-offer midpoint bounded cleanly at min_tolerance
    next_ask = max(ev['min_tolerance'], int(round((session['ask_value'] + ev['min_tolerance']) / 2)))
    session['ask_value'] = next_ask
    session['last_note'] = f"Counter-offer: {next_ask} cr (patience {session['patience']}/{session['max_patience']})."
    return {
        'ok': True,
        'status': 'open',
        'verdict': 'counter_offer',
        'counter_value': next_ask,
        'rejected_receipt': rejected_receipt,
        'eval': ev,
        'session': session,
    }


def render_negotiation_modmenu(session: dict, card: dict) -> dict:
    """Build a strictly valid KotOR `ModMenuScreen` payload for ongoing bargaining."""
    npc_name = str(session.get('npc_name') or card.get('name') or 'Arbiter')
    ask_v = int(session.get('ask_value') or 0)
    off_v = int(session.get('offer_value') or 0)
    fair_v = int(session.get('fair_value') or ask_v)
    pat = int(session.get('patience') or 0)
    max_pat = max(1, int(session.get('max_patience') or 3))
    fairness = int(round((off_v / max(1, fair_v)) * 100))

    desc_lines = [
        f"Topic: {session.get('topic', 'Terms')}",
        f"Their Ask: {ask_v} cr | Your Offer: {off_v} cr",
        f"Fairness Balance: {fairness}% | Patience: {pat}/{max_pat}",
        str(session.get('last_note') or 'Adjust terms or make an offer.'),
    ]
    low_step = max(10, int(round(ask_v * 0.55)))
    fair_step = max(int(session.get('min_tolerance') or ask_v), int(round(ask_v * 0.90)))
    full_step = max(ask_v, fair_v)

    spec = {
        'button': 'Negotiation Table'[:24],
        'title': settings_page._clip_utf8(f"BARGAIN: {npc_name.upper()}", 40),
        'text': settings_page._wrap_desc(desc_lines, width=44).replace('—', '-')[:1990],
        'rows': [
            f"1. Test Low Offer ({low_step} cr)"[:62],
            f"2. Propose Balanced Offer ({fair_step} cr)"[:62],
            f"3. Meet Full Terms ({full_step} cr)"[:62],
            '4. Press With Reputation / Intimidate'[:62],
            '5. Walk Away'[:62],
        ],
        'back': 'Leave Table',
    }
    return settings_page._validate_spec(spec)
