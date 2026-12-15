"""Agentic NPC Decision Validator, ToneRead & D&D Trait Bands (`AILIVE-2`).

Enforces `KennyG1990/x4_AiLive`'s core contract (`SPEC-416-v2`, `aic_temper.lua`):
  **"LLM decides WHAT inside deterministic reality/dice bands;
     validators enforce WHETHER with visible rejection receipts."**

An invalid LLM proposal NEVER mutates state and is NEVER silently substituted with
another valid action—instead it returns `ok=False`, appends a bounded receipt to
`card['receipts']`, and surfaces an explicit reason for follow-up turns.
"""
from __future__ import annotations

import hashlib
import math
import random
import time

from . import ailive_cards as cards_mod
from . import ailive_gossip as gossip_mod

VALID_NPC_ACTIONS: frozenset[str] = frozenset((
    'none',
    'accept_offer',
    'counter_offer',
    'refuse_offer',
    'dispatch_contract',
    'adjust_local_tariff',
    'share_intel',
    'guard_secret',
    'issue_local_bounty',
    'call_guards',
    'start_induction',
    'complete_induction',
    'check_turnin',
    'offer_storylet',
    'open_board',
    'reveal_lore_lead',
))

TONE_VALUES = ('threatening', 'hostile', 'transactional', 'respectful', 'neutral')
TONE_READ_PROMPT_V = 'mmo_tone_v1'
TONE_READ_SCHEMA = {
    'type': 'object',
    'additionalProperties': False,
    'properties': {
        'tone': {'type': 'string', 'enum': list(TONE_VALUES)},
        'threat': {'type': 'boolean'},
        'insult': {'type': 'boolean'},
        'respect': {'type': 'boolean'},
        'bribe': {'type': 'boolean'},
    },
    'required': ['tone', 'threat', 'insult', 'respect', 'bribe'],
}

_THREAT_WORDS = ('kill', 'die', 'burn', 'destroy', 'crush', 'threat', 'blaster', 'saber', 'execute', 'regret')
_INSULT_WORDS = ('coward', 'fool', 'idiot', 'scum', 'pathetic', 'worthless', 'corrupt', 'traitor', 'lapdog', 'liar')
_RESPECT_WORDS = ('please', 'honor', 'honour', 'respect', 'master', 'commander', 'serve', 'alliance', 'thank', 'greetings')
_BRIBE_WORDS = ('credit', 'credits', 'bribe', 'pay', 'credits', 'offer', 'deal', 'price', 'fee', 'buy')


def explicit_tone(
    tone: str = 'neutral',
    *,
    respect: int = 0,
    threat: int = 0,
    insult: int = 0,
    bribe: int = 0,
    source: str = 'explicit',
) -> dict:
    """Construct a validated canonical tone dict for fixed UI choices or structured answers."""
    clean_tone = str(tone or 'neutral').strip().lower()
    if clean_tone not in TONE_VALUES:
        clean_tone = 'neutral'
    t_cnt = max(0, min(5, int(threat or 0)))
    i_cnt = max(0, min(5, int(insult or 0)))
    r_cnt = max(0, min(5, int(respect or 0)))
    b_cnt = max(0, min(5, int(bribe or 0)))
    if clean_tone == 'threatening' and t_cnt == 0:
        t_cnt = 1
    elif clean_tone == 'hostile' and i_cnt == 0 and t_cnt == 0:
        i_cnt = 1
    elif clean_tone == 'respectful' and r_cnt == 0:
        r_cnt = 1
    elif clean_tone == 'transactional' and b_cnt == 0:
        b_cnt = 1
    hostility = min(100, (t_cnt * 45) + (i_cnt * 35))
    return {
        'tone': clean_tone,
        'hostility': int(hostility),
        'respect': int(r_cnt),
        'threat': int(t_cnt),
        'insult': int(i_cnt),
        'bribe': int(b_cnt),
        'keywords': [],
        'source': str(source or 'explicit'),
    }


def tone_read_messages(speech: str) -> list[dict]:
    """Closed-choice Jev-style ToneRead prompt (`mmo_tone_v1`) defining each tone and yes/no check."""
    sys_msg = (
        "Read the player's latest spoken line to a Star Wars KotOR NPC and classify ONLY its tone.\n"
        "Definitions for `tone`:\n"
        "- \"threatening\": coerces, intimidates, warns of harm/arson/retaliation, or issues an ultimatum (even veiled or polite).\n"
        "- \"hostile\": mocks, insults, belittles, or shows open contempt without a direct threat of harm.\n"
        "- \"transactional\": bargains, names a price, asks for terms, or offers credits/items without warmth or menace.\n"
        "- \"respectful\": shows courtesy, deference, honor, thanks, or cooperative goodwill.\n"
        "- \"neutral\": plain question, greeting, or statement with none of the above.\n"
        "Separate yes/no booleans (`threat`, `insult`, `respect`, `bribe`): true ONLY when clearly present in the line."
    )
    user_msg = str(speech or '').strip()[:240] or '...'
    return [
        {'role': 'system', 'content': sys_msg},
        {'role': 'user', 'content': user_msg},
    ]


def tone_from_model_choice(choice: dict) -> dict:
    """Strictly validate closed-choice model ToneRead output into canonical server tone bands."""
    if not isinstance(choice, dict):
        raise ValueError('tone output must be a JSON object')
    tone = str(choice.get('tone') or '').strip().lower()
    if tone not in TONE_VALUES:
        raise ValueError(f'invalid tone {tone!r}')
    flags: dict[str, bool] = {}
    for key in ('threat', 'insult', 'respect', 'bribe'):
        val = choice.get(key)
        if not isinstance(val, bool):
            raise ValueError(f'{key} must be a boolean')
        flags[key] = val
    # Enforce structural consistency with closed definitions
    if tone == 'threatening':
        flags['threat'] = True
    elif tone == 'hostile' and not flags['threat']:
        flags['insult'] = True
    elif tone == 'respectful':
        flags['respect'] = True
    elif tone == 'transactional':
        flags['bribe'] = True
    hostility = min(100, (45 if flags['threat'] else 0) + (35 if flags['insult'] else 0))
    if tone in ('threatening', 'hostile') and hostility < 35:
        hostility = 45 if tone == 'threatening' else 35
    return {
        'tone': tone,
        'hostility': int(hostility),
        'respect': 1 if flags['respect'] else 0,
        'threat': 1 if flags['threat'] else 0,
        'insult': 1 if flags['insult'] else 0,
        'bribe': 1 if flags['bribe'] else 0,
        'keywords': [],
        'source': 'model',
        'prompt_version': TONE_READ_PROMPT_V,
    }


def read_player_tone_lexical(speech: str) -> dict:
    """Deterministic lexical ToneRead fallback (last-resort offline / capped fallback only)."""
    txt = str(speech or '').lower()
    words = [w.strip('.,!?;:\'"()[]') for w in txt.split() if w.strip()]
    threat = sum(1 for w in words if w in _THREAT_WORDS)
    insult = sum(1 for w in words if w in _INSULT_WORDS)
    respect = sum(1 for w in words if w in _RESPECT_WORDS)
    bribe = sum(1 for w in words if w in _BRIBE_WORDS)
    if '!' in txt and (threat + insult) > 0:
        threat += 1

    hostility = min(100, (threat * 28) + (insult * 20))
    if threat > 0:
        tone = 'threatening'
    elif insult > 0:
        tone = 'hostile'
    elif bribe > 0 and respect == 0:
        tone = 'transactional'
    elif respect > 0:
        tone = 'respectful'
    else:
        tone = 'neutral'

    matched = [w for w in words if w in _THREAT_WORDS or w in _INSULT_WORDS or w in _RESPECT_WORDS or w in _BRIBE_WORDS][:6]
    return {
        'tone': tone,
        'hostility': int(hostility),
        'respect': int(min(5, respect)),
        'threat': int(min(5, threat)),
        'insult': int(min(5, insult)),
        'bribe': int(min(5, bribe)),
        'keywords': matched,
        'source': 'lexical_fallback',
    }


def read_player_tone(speech: str, *, classifier=None) -> dict:
    """Classify player tone via live closed-choice classifier when supplied, falling back to lexical."""
    if callable(classifier) and str(speech or '').strip():
        try:
            got = classifier(speech)
            if isinstance(got, dict) and str(got.get('tone') or '').strip().lower() in TONE_VALUES:
                return got
        except Exception:
            pass
    return read_player_tone_lexical(speech)


def compute_dnd_band(
    card: dict,
    player_name: str,
    tone: dict,
    *,
    player_persuade: int = 0,
    player_level: int = 1,
    rng=None,
) -> dict:
    """Compute a deterministic d20 D&D contest roll modified by NPC traits, trust, fear, and tone."""
    traits = (card or {}).get('traits') or {'duty': 5, 'suspicion': 5, 'greed': 5, 'nerve': 5}
    rel = cards_mod.get_player_relation(card, player_name)
    suspicion = int(traits.get('suspicion', 5))
    duty = int(traits.get('duty', 5))
    nerve = int(traits.get('nerve', 5))
    trust = int(rel.get('trust', 0))
    fear = int(rel.get('fear', 0))

    if rng is not None:
        roll = int(rng.randint(1, 20))
    else:
        seed_raw = f"{card.get('npc_key', 'npc')}:{player_name}:{tone.get('tone', 'neutral')}:{len(card.get('mem_prose') or ())}"
        digest = hashlib.sha256(seed_raw.encode('utf-8', 'replace')).digest()
        roll = 1 + (digest[0] % 20)

    dc = 10 + (suspicion // 2) + (duty // 3)
    dc -= max(-4, min(4, trust // 20))
    if tone.get('threat') and fear > 20 and nerve < 7:
        dc -= 2
    elif tone.get('hostility', 0) >= 35:
        dc += 4
    elif tone.get('respect', 0) > 0:
        dc -= 2
    dc = max(6, min(26, int(dc)))

    persuade_bonus = max(0, min(12, int(player_persuade or 0))) + max(0, min(4, (int(player_level or 1) - 1) // 5))
    mod = persuade_bonus + max(-3, min(4, trust // 25))
    total = roll + mod
    margin = total - dc
    if margin >= 4:
        outcome = 'favorable'
    elif margin >= 0:
        outcome = 'pass'
    elif margin >= -4:
        outcome = 'guarded'
    else:
        outcome = 'refused'
    return {
        'dc': dc,
        'roll': roll,
        'modifier': mod,
        'total': total,
        'margin': margin,
        'outcome': outcome,
    }


def _parse_strict_int(val) -> int:
    if isinstance(val, bool):
        raise ValueError(f'Boolean is invalid for integer field: {val!r}')
    if isinstance(val, float) and not math.isfinite(val):
        raise ValueError(f'Non-finite float is invalid for integer field: {val!r}')
    return int(val)


def _parse_strict_float(val) -> float:
    if isinstance(val, bool):
        raise ValueError(f'Boolean is invalid for numeric field: {val!r}')
    out = float(val)
    if not math.isfinite(out):
        raise ValueError(f'Non-finite float is invalid for numeric field: {val!r}')
    return out


def _reject(card: dict, action: str, reason: str, *, now: float | None = None) -> dict:
    clean = ' '.join(str(reason or 'Action rejected by server validator.').split())[:140]
    cards_mod.record_rejection_receipt(card, clean, action=action, now=now)
    return {
        'ok': False,
        'accepted_action': 'none',
        'proposed_action': action,
        'reason': clean,
        'receipt': {'action': action, 'reason': clean},
        'state_mutated': False,
    }


def validate_npc_decision(
    card: dict,
    player_name: str,
    proposed: dict,
    ctx: dict,
    *,
    now: float | None = None,
) -> dict:
    """Validate an LLM NPC decision strictly against server truth, catalog, authority, and OPSEC.

    Returns `{ok, accepted_action, reason, receipt, payload, state_mutated}`.
    Never silently rewrites an invalid action into another valid action.
    """
    ts = float(time.time() if now is None else now)
    if proposed is None:
        prop = {}
    elif isinstance(proposed, dict):
        prop = dict(proposed)
    else:
        return _reject(card, 'invalid_payload', 'Proposed NPC decision must be a JSON object.', now=ts)
    action = str(prop.get('action') or prop.get('proposed_action') or 'none').strip()
    if action not in VALID_NPC_ACTIONS:
        return _reject(card, action or 'unknown', f"Unknown NPC action '{action}'.", now=ts)

    npc = ctx.get('npc') or {}
    role = str(npc.get('role') or card.get('role') or 'npc').strip().lower()
    fid = str(npc.get('faction_id') or card.get('faction_id') or '').strip().lower()

    if action in ('none', 'refuse_offer', 'guard_secret'):
        return {
            'ok': True,
            'accepted_action': action,
            'proposed_action': action,
            'reason': '',
            'receipt': None,
            'payload': prop,
            'state_mutated': False,
        }

    # Catalog & credit validation whenever reward_item or credit_amount is proposed
    valid_catalog = set(ctx.get('valid_catalog') or ())
    reward_item = str(prop.get('reward_item') or '').strip()
    if reward_item and valid_catalog and reward_item not in valid_catalog:
        return _reject(card, action, f"Hallucinated reward item '{reward_item}' not in server catalog.", now=ts)

    for cred_key in ('credit_amount', 'bounty_credits', 'offer_credits'):
        if cred_key in prop and prop[cred_key] is not None:
            try:
                cval = _parse_strict_int(prop[cred_key])
            except (TypeError, ValueError, OverflowError):
                return _reject(card, action, f"Invalid non-integer {cred_key}.", now=ts)
            max_cap = int(ctx.get('max_credit_transfer', 25000) or 25000)
            if cval < 0 or cval > max_cap:
                return _reject(card, action, f"Out-of-bounds {cred_key}={cval} (must be 0..{max_cap}).", now=ts)

    if action == 'accept_offer':
        neg = ctx.get('negotiation')
        if not isinstance(neg, dict):
            return _reject(card, action, 'No active negotiation session.', now=ts)
        min_tol = int(neg.get('min_tolerance') or 0)
        try:
            offer_val = _parse_strict_int(prop.get('offer_value', neg.get('offer_value', 0)) or 0)
        except (TypeError, ValueError, OverflowError):
            return _reject(card, action, 'Invalid non-integer offer_value.', now=ts)
        if offer_val < min_tol:
            return _reject(card, action, f"Offer {offer_val} cr is below NPC tolerance floor {min_tol} cr.", now=ts)

    elif action == 'counter_offer':
        neg = ctx.get('negotiation')
        if not isinstance(neg, dict):
            return _reject(card, action, 'No active negotiation session to counter.', now=ts)
        max_cap = int(ctx.get('max_credit_transfer', 25000) or 25000)
        raw_counter = prop.get('counter_credits', neg.get('min_tolerance', 0))
        try:
            counter_val = _parse_strict_int(0 if raw_counter is None else raw_counter)
        except (TypeError, ValueError, OverflowError):
            return _reject(card, action, 'Invalid non-integer counter_credits.', now=ts)
        if counter_val < 0 or counter_val > max_cap:
            return _reject(card, action, f"Out-of-bounds counter_credits={counter_val} (must be 0..{max_cap}).", now=ts)

    elif action == 'start_induction':
        ind_st = str((ctx.get('induction_status') or {}).get('status') or '')
        if role != 'leader' or not fid:
            return _reject(card, action, f"Role '{role}' lacks faction induction authority.", now=ts)
        if ind_st != 'eligible':
            detail = str((ctx.get('induction_status') or {}).get('detail') or f'Induction ineligible ({ind_st}).')
            return _reject(card, action, detail, now=ts)

    elif action in ('complete_induction', 'check_turnin'):
        active = ctx.get('active_quests') or ()
        ready = any(
            q.get('stage_kind') == 'return_turnin' and (q.get('has_required_item') or not q.get('requires_item'))
            for q in active
        )
        if not ready:
            return _reject(card, action, 'No completed quest or required proof ready for turn-in.', now=ts)

    elif action in ('offer_storylet', 'dispatch_contract'):
        offers = ctx.get('available_offers') or ()
        if not offers and not ctx.get('allow_custom_dispatch'):
            return _reject(card, action, 'No validated contract offers available in this zone.', now=ts)
        if 'offer_index' in prop and prop['offer_index'] is not None:
            try:
                idx = _parse_strict_int(prop['offer_index'])
            except (TypeError, ValueError, OverflowError):
                return _reject(card, action, 'Invalid non-integer offer_index.', now=ts)
            if idx < 0 or idx >= len(offers):
                return _reject(card, action, f'offer_index {idx} outside available offers.', now=ts)
        if role not in ('quest_broker', 'leader', 'officer', 'bounty', 'commander') and not offers:
            return _reject(card, action, f"Role '{role}' cannot dispatch contracts.", now=ts)

    elif action == 'open_board':
        if ctx.get('can_open_board') is False:
            return _reject(card, action, 'Job board UI unavailable in current zone.', now=ts)

    elif action == 'adjust_local_tariff':
        if not bool(ctx.get('can_adjust_tariff')) or role not in ('quartermaster', 'leader', 'commander'):
            return _reject(card, action, f"Role '{role}' has no local tariff authority.", now=ts)
        raw_delta = prop.get('tariff_delta_pct', 0.0)
        try:
            delta = 0.0 if raw_delta is None else _parse_strict_float(raw_delta)
        except (TypeError, ValueError, OverflowError):
            return _reject(card, action, 'Invalid non-finite tariff_delta_pct.', now=ts)
        if delta < -15.0 or delta > 25.0:
            return _reject(card, action, f'Tariff delta {delta}% outside -15%..+25% band.', now=ts)

    elif action == 'share_intel':
        secret_id = str(prop.get('secret_id') or '').strip()
        ledger = card.get('ledger') or ()
        target_secret = next((s for s in ledger if s.get('secret_id') == secret_id), None) if secret_id else (ledger[-1] if ledger else None)
        if target_secret is None:
            return _reject(card, action, 'NPC holds no secret matching requested secret_id.', now=ts)
        tier_rank = gossip_mod.SECRET_TIERS.get(str(target_secret.get('tier') or 'operational'), 2)
        duty = int((card.get('traits') or {}).get('duty', 5))
        if tier_rank >= 2 and (duty >= 7 or role == 'secret') and not gossip_mod.is_loose_lips(card):
            return _reject(card, action, 'OPSEC duty lock prevents sharing operational+ intel.', now=ts)

    elif action == 'issue_local_bounty':
        if role not in ('bounty', 'commander', 'leader', 'officer'):
            return _reject(card, action, f"Role '{role}' cannot issue official local bounties.", now=ts)

    elif action == 'call_guards':
        if bool(ctx.get('is_safe_zone')):
            pass  # Security guards in safe hubs can still be alerted on threats

    return {
        'ok': True,
        'accepted_action': action,
        'proposed_action': action,
        'reason': '',
        'receipt': None,
        'payload': prop,
        'state_mutated': action != 'none',
    }
