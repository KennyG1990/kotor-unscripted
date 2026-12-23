"""Force-Bond tiers between the player and a Force-using Player2 companion (BOND-1 Phase 1: Tiers 1-3).

Phase 1 (cleared by Ken in #182 ruling #8) covers Tiers 1-3 — location sense,
distant voice across the bond distance, and emotion/condition/drift sense —
plus willing vs. forced formation, play-time growth with low-loyalty and
distance pauses, and check-in / break-save weakening. Combat-boon tiers
(5, 7, 8, 10) wait on Ken settling North Star companion principle 2.
"""
import math
import random
import time

from . import jedi
from . import loyalty
from . import talk as talking
from .build import modifier
from .persona import how_far, looks
from .profile import FORCED_MIND_STEP, side

MAX_CLEARED_TIER = 3
MAX_SPEC_TIER = 10
HIRED_COMPANION_MAX_TIER = MAX_SPEC_TIER
COMBAT_BOON_TIERS = {
    5: 'coordinated_reroll',
    7: 'shared_self_force_power',
    8: 'bond_cheat_death',
    10: 'bond_damage_heal_share',
}
DEFAULT_MINUTES_PER_WEEK = 60.0
FORCED_DARK_SHIFT = -10
HARD_REFUSE_TRUST = 20
CAUTIOUS_TRUST = 40

TIER_DISTANCES_M = {
    1: 3.0,
    2: 9.0,
    3: 90.0,
}

BREAK_DCS = {
    1: 13,
    2: 14,
    3: 15,
    4: 16,
    5: 17,
    6: 19,
    7: 20,
    8: 21,
    9: 22,
    10: 23,
}

VALID_STATUSES = ('none', 'active', 'broken')

OFFER_LABEL = '[Suggest forming a Force-Bond]'
OFFER_SAID = 'We both walk with the Force now. Would you open a Force-Bond between us?'
MANAGE_LABEL = '[Check your Force-Bond]'
MANAGE_SAID = 'Let us pause and feel where the Force-Bond between us stands.'
FORCE_INSIST_LABEL = '[Force the Force-Bond open anyway]'
FORCE_INSIST_SAID = 'I am not asking again — stop fighting me and let the Force bind us.'
BREAK_CHECKIN_LABEL = '[Ask how the Force-Bond sits with them]'
BREAK_CHECKIN_SAID = 'Be honest with me — do you still want this Force-Bond between us, or would you pull away?'
BREAK_SEVER_LABEL = '[Release and sever the Force-Bond]'
BREAK_SEVER_SAID = 'Let us release the Force-Bond between us and stand apart.'

BOND_OFFER_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['willing', 'reply', 'thought'],
    properties=dict(
        willing=dict(type='boolean'),
        reply=dict(type='string', maxLength=420),
        thought=dict(type='string', maxLength=260),
    ),
)

BOND_CHECKIN_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['willing', 'reply', 'thought'],
    properties=dict(
        willing=dict(type='boolean'),
        reply=dict(type='string', maxLength=420),
        thought=dict(type='string', maxLength=260),
    ),
)

_COMPASS = (
    'north', 'northeast', 'east', 'southeast',
    'south', 'southwest', 'west', 'northwest',
)


def _safe_int(val, default=0, *, minimum=None, maximum=None):
    """Coerce value to finite int, rejecting bool, None, NaN, and Inf."""
    if isinstance(val, bool) or val is None:
        return default
    try:
        num = float(val) if isinstance(val, (int, float, str)) else float(int(val))
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(num):
        return default
    out = int(num)
    if minimum is not None and out < minimum:
        out = minimum
    if maximum is not None and out > maximum:
        out = maximum
    return out


def _safe_float(val, default=0.0, *, minimum=None, maximum=None):
    """Coerce value to finite float, rejecting bool, None, NaN, and Inf."""
    if isinstance(val, bool) or val is None:
        return default
    try:
        out = float(val)
    except (TypeError, ValueError, OverflowError):
        return default
    if not math.isfinite(out):
        return default
    if minimum is not None and out < minimum:
        out = minimum
    if maximum is not None and out > maximum:
        out = maximum
    return out


def default_state():
    """Fresh Force-Bond state stored on `profile['force_bond']`."""
    return dict(
        status='none',
        tier=0,
        willing=True,
        forced_attempted=False,
        forced_resisted=False,
        minutes_together=0.0,
        formed_played=0,
        last_partner_align=None,
    )


def clean_state(raw, *, max_tier=MAX_CLEARED_TIER):
    """Validate and normalize persisted `profile['force_bond']` (or hired-companion bond) state."""
    base = default_state()
    if not isinstance(raw, dict):
        return base
    cap = _safe_int(max_tier, MAX_CLEARED_TIER, minimum=1, maximum=MAX_SPEC_TIER)
    status = raw.get('status')
    if status in VALID_STATUSES:
        base['status'] = status
    tier = raw.get('tier')
    if type(tier) is int:
        base['tier'] = max(0, min(cap, tier))
    if base['status'] == 'active':
        base['tier'] = max(1, min(cap, base['tier']))
    else:
        base['tier'] = 0
    if isinstance(raw.get('willing'), bool):
        base['willing'] = raw['willing']
    if isinstance(raw.get('forced_attempted'), bool):
        base['forced_attempted'] = raw['forced_attempted']
    if isinstance(raw.get('forced_resisted'), bool):
        base['forced_resisted'] = raw['forced_resisted']
    mins = raw.get('minutes_together')
    if isinstance(mins, (int, float)) and not isinstance(mins, bool) and math.isfinite(float(mins)) and mins >= 0:
        base['minutes_together'] = round(float(mins), 3)
    formed = raw.get('formed_played')
    if type(formed) is int and formed >= 0:
        base['formed_played'] = formed
    align = raw.get('last_partner_align')
    if type(align) is int and 0 <= align <= 100:
        base['last_partner_align'] = align
    return base


def bond_distance(tier):
    """Maximum bond distance for `tier`: float meters (1-3), `'area'` (4-5), or `'server'` (6-10)."""
    t = _safe_int(tier, 0)
    if t <= 0:
        return 0.0
    if t in TIER_DISTANCES_M:
        return TIER_DISTANCES_M[t]
    if t <= 5:
        return 'area'
    return 'server'


def within_bond_distance(tier, dist_m, *, same_area=True):
    """True when bond-mates are within `bond_distance(tier)`."""
    limit = bond_distance(tier)
    if not limit:
        return False
    if limit == 'server':
        return True
    if not same_area:
        return False
    if limit == 'area':
        return True
    if not isinstance(dist_m, (int, float)) or isinstance(dist_m, bool):
        return False
    d = float(dist_m)
    if not math.isfinite(d) or d < 0:
        return False
    return d <= float(limit) + 1e-6


def minutes_for_next_tier(tier, minutes_per_week=DEFAULT_MINUTES_PER_WEEK, *, max_tier=MAX_CLEARED_TIER):
    """Minutes of bonded play needed to advance from `tier` to `tier + 1`, or None at cap."""
    t = _safe_int(tier, 0)
    cap = _safe_int(max_tier, MAX_CLEARED_TIER, minimum=1, maximum=MAX_SPEC_TIER)
    if t < 1 or t >= cap:
        return None
    mpw = _safe_float(minutes_per_week, DEFAULT_MINUTES_PER_WEEK)
    if mpw <= 0.0:
        mpw = DEFAULT_MINUTES_PER_WEEK
    return round((t + 1) * mpw, 3)


def tier_effects(tier, *, hired_companion=False):
    """Pure capability descriptor for `tier` (Phase 1 caps single-player combat boons empty;
    Persistent Galaxy hired companions unlock combat Tiers 5, 7, 8, 10)."""
    t = _safe_int(tier, 0, minimum=0, maximum=MAX_SPEC_TIER)
    combat_boons = (
        tuple(name for req_tier, name in COMBAT_BOON_TIERS.items() if t >= req_tier)
        if hired_companion
        else ()
    )
    return dict(
        tier=t,
        sense_location=t >= 1,
        distant_voice=t >= 2,
        sense_emotions=t >= 3,
        distance=bond_distance(t),
        combat_boons=combat_boons,
    )


def hired_companion_bond_summary(raw, *, minutes_per_week=DEFAULT_MINUTES_PER_WEEK):
    """Return Persistent Galaxy hired-companion Force-Bond summary (up to Tier 10)."""
    st = clean_state(raw, max_tier=HIRED_COMPANION_MAX_TIER)
    tier = st['tier']
    effects = tier_effects(tier, hired_companion=True)
    return dict(
        status=st['status'],
        tier=tier,
        max_tier=HIRED_COMPANION_MAX_TIER,
        distance=effects['distance'],
        combat_boons=effects['combat_boons'],
        minutes_together=round(st['minutes_together'], 1),
        next_tier_minutes=(
            minutes_for_next_tier(tier, minutes_per_week=minutes_per_week, max_tier=HIRED_COMPANION_MAX_TIER)
            if st['status'] == 'active'
            else None
        ),
    )


def panel_view(raw):
    """Read-only Force-Bond summary safe for `controller.snapshot()`."""
    st = clean_state(raw)
    dist = bond_distance(st['tier'])
    dist_label = (
        'inactive' if not dist else
        f'{dist:g} m' if isinstance(dist, (int, float)) else
        'same area' if dist == 'area' else 'anywhere on server'
    )
    return dict(
        status=st['status'],
        tier=st['tier'],
        max_cleared_tier=MAX_CLEARED_TIER,
        willing=st['willing'],
        forced_attempted=st['forced_attempted'],
        forced_resisted=st['forced_resisted'],
        minutes_together=round(st['minutes_together'], 1),
        next_tier_minutes=minutes_for_next_tier(st['tier']) if st['status'] == 'active' else None,
        distance=dist_label,
        effects=tier_effects(st['tier']),
    )


def can_offer_bond(profile, own_sheet, place, *, active_peer_bond=False):
    """True when player and companion both hold Force classes and no active bond exists."""
    if active_peer_bond:
        return False
    if jedi.player_jedi_level(place) <= 0 or not jedi.companion_has_jedi_class(own_sheet):
        return False
    st = clean_state((profile or {}).get('force_bond'))
    return st['status'] != 'active'


def can_manage_bond(profile, own_sheet, place):
    """True when an active Force-Bond exists between eligible Force-using partners."""
    if jedi.player_jedi_level(place) <= 0 or not jedi.companion_has_jedi_class(own_sheet):
        return False
    st = clean_state((profile or {}).get('force_bond'))
    return st['status'] == 'active' and st['tier'] >= 1


def player_force_dc(player_stats, place=None):
    """Player's Force-Bond insistence DC on COMBAT-2 scale: 10 + level // 2 + max(wis_mod, cha_mod)."""
    stats = player_stats if isinstance(player_stats, dict) else {}
    lvl = stats.get('level')
    if type(lvl) is not int or lvl < 1:
        classes = (place or {}).get('playerClasses') if isinstance(place, dict) else ()
        lvl = sum(_safe_int(c.get('level'), 0, minimum=0) for c in (classes or ()) if isinstance(c, dict))
    lvl = _safe_int(lvl, 1, minimum=1)
    wis = stats.get('wisdom') if type(stats.get('wisdom')) is int else 10
    cha = stats.get('charisma') if type(stats.get('charisma')) is int else 10
    return 10 + (lvl // 2) + max(modifier(wis), modifier(cha))


def companion_will_bonus(own_sheet):
    """Companion's Will save bonus from `coopsheet`, or level//2 + Wisdom modifier fallback."""
    if isinstance(own_sheet, dict):
        saves = own_sheet.get('saves')
        if isinstance(saves, dict) and type(saves.get('will')) is int:
            return int(saves['will'])
    lvl = max(1, jedi.companion_level(own_sheet))
    wis = jedi.wisdom_score_of(own_sheet)
    return max(0, lvl // 2) + modifier(wis)


def _roll_d20(rng=None):
    gen = rng or random.SystemRandom()
    if hasattr(gen, 'randint'):
        return int(gen.randint(1, 20))
    return 1 + int(gen.random() * 20) % 20


def roll_forced_bond(player_dc, own_sheet, *, rng=None):
    """Roll companion's Will save against `player_dc`. Return dict(roll, bonus, total, dc, resisted)."""
    dc = _safe_int(player_dc, 10)
    bonus = companion_will_bonus(own_sheet)
    roll = _roll_d20(rng)
    total = roll + bonus
    return dict(roll=roll, bonus=bonus, total=total, dc=dc, resisted=(total >= dc))


def roll_break_save(tier, own_sheet, *, rng=None):
    """Roll companion's break save against `BREAK_DCS[tier]`. Success lowers tier by 1."""
    t = _safe_int(tier, 1, minimum=1, maximum=MAX_SPEC_TIER)
    dc = BREAK_DCS[t]
    bonus = companion_will_bonus(own_sheet)
    roll = _roll_d20(rng)
    total = roll + bonus
    return dict(roll=roll, bonus=bonus, total=total, dc=dc, broke=(total >= dc))


def form_bond(state, *, willing=True, played=0, partner_align=None):
    """Activate Tier 1 Force-Bond (willing or forced)."""
    nxt = clean_state(state)
    nxt['status'] = 'active'
    nxt['tier'] = 1
    nxt['willing'] = bool(willing)
    nxt['forced_attempted'] = bool(nxt['forced_attempted'] or (not willing))
    nxt['forced_resisted'] = False
    nxt['minutes_together'] = 0.0
    nxt['formed_played'] = _safe_int(played, 0, minimum=0)
    if type(partner_align) is int and 0 <= partner_align <= 100:
        nxt['last_partner_align'] = partner_align
    return nxt


def weaken_or_break(state, *, full_sever=False, played=0):
    """Lower active bond tier by 1, or break completely from Tier 1 / explicit sever."""
    nxt = clean_state(state)
    if nxt['status'] != 'active':
        return nxt, dict(changed=False, broken=False, was_tier=0, tier=0)
    was_tier = nxt['tier']
    if full_sever or was_tier <= 1:
        nxt['status'] = 'broken'
        nxt['tier'] = 0
        nxt['minutes_together'] = 0.0
        return nxt, dict(changed=True, broken=True, was_tier=was_tier, tier=0)
    nxt['tier'] = was_tier - 1
    nxt['minutes_together'] = 0.0
    return nxt, dict(changed=True, broken=False, was_tier=was_tier, tier=nxt['tier'])


def progress(
    state,
    minutes_together,
    band,
    *,
    within_distance=True,
    minutes_per_week=DEFAULT_MINUTES_PER_WEEK,
    max_tier=MAX_CLEARED_TIER,
    played=0,
):
    """Advance bonded play time and rank up tiers (single-player defaults to `MAX_CLEARED_TIER`,
    while Persistent Galaxy hired companions can pass `max_tier=HIRED_COMPANION_MAX_TIER`).

    Pauses cleanly when `band == 'low'` or `not within_distance`.
    """
    cap = _safe_int(max_tier, MAX_CLEARED_TIER, minimum=1, maximum=MAX_SPEC_TIER)
    nxt = clean_state(state, max_tier=cap)
    mins = _safe_float(minutes_together, 0.0, minimum=0.0)
    if nxt['status'] != 'active' or nxt['tier'] >= cap:
        return nxt, dict(advanced=False, paused_reason=None, tier=nxt['tier'])
    if band == 'low':
        return nxt, dict(advanced=False, paused_reason='low_loyalty', tier=nxt['tier'])
    if not within_distance:
        return nxt, dict(advanced=False, paused_reason='out_of_range', tier=nxt['tier'])
    nxt['minutes_together'] = round(nxt['minutes_together'] + mins, 3)
    was_tier = nxt['tier']
    while nxt['tier'] < cap:
        needed = minutes_for_next_tier(nxt['tier'], minutes_per_week=minutes_per_week, max_tier=cap)
        if needed is None or nxt['minutes_together'] + 1e-6 < needed:
            break
        nxt['minutes_together'] = round(max(0.0, nxt['minutes_together'] - needed), 3)
        nxt['tier'] += 1
    return nxt, dict(
        advanced=nxt['tier'] > was_tier,
        was_tier=was_tier,
        tier=nxt['tier'],
        paused_reason=None,
    )


def compass_direction(own_pos, leader_pos):
    """Plain-language compass heading and distance phrase without raw coordinates."""
    if (
        not isinstance(own_pos, (list, tuple))
        or not isinstance(leader_pos, (list, tuple))
        or len(own_pos) < 2
        or len(leader_pos) < 2
    ):
        return ''
    ox = _safe_float(own_pos[0], math.nan)
    oy = _safe_float(own_pos[1], math.nan)
    lx = _safe_float(leader_pos[0], math.nan)
    ly = _safe_float(leader_pos[1], math.nan)
    if not (math.isfinite(ox) and math.isfinite(oy) and math.isfinite(lx) and math.isfinite(ly)):
        return ''
    dx = lx - ox
    dy = ly - oy
    dist = math.hypot(dx, dy)
    if not math.isfinite(dist):
        return ''
    if dist < 1.25:
        return 'right beside you'
    angle = math.degrees(math.atan2(dx, dy)) % 360.0
    idx = int((angle + 22.5) // 45.0) % 8
    heading = _COMPASS[idx]
    far_words = how_far(dist) or 'farther off'
    return f'to the {heading}, {far_words}'


def context_distance(context):
    """Extract `(same_area, dist_m)` from a controller context dict."""
    if not isinstance(context, dict):
        return True, None
    if context.get('same_area') is False:
        return False, None
    own = context.get('own') if isinstance(context.get('own'), dict) else {}
    leader = context.get('leader') if isinstance(context.get('leader'), dict) else {}
    if isinstance(own.get('pos'), (list, tuple)) and isinstance(leader.get('pos'), (list, tuple)):
        if len(own['pos']) >= 2 and len(leader['pos']) >= 2:
            op = (_safe_float(own['pos'][0], math.nan), _safe_float(own['pos'][1], math.nan))
            lp = (_safe_float(leader['pos'][0], math.nan), _safe_float(leader['pos'][1], math.nan))
            if all(math.isfinite(v) for v in (*op, *lp)):
                return True, math.dist(op, lp)
    lid = leader.get('id')
    if lid is not None:
        for obj in context.get('nearby') or ():
            if isinstance(obj, dict) and obj.get('id') == lid and isinstance(obj.get('dist'), (int, float)) and not isinstance(obj.get('dist'), bool):
                d = float(obj['dist'])
                if math.isfinite(d) and d >= 0.0:
                    return True, d
    return True, None


def _context_within_bond(tier, context):
    """True unless `context` shows different area or positions beyond `bond_distance(tier)`."""
    same_area, dist_m = context_distance(context)
    if not same_area:
        return False
    if dist_m is None:
        return True
    return within_bond_distance(tier, dist_m, same_area=True)


def bond_brief(profile, context=None, *, recent_losses=(), prev_align=None):
    """Prompt section summarizing active Tier 1-3 bond sensations, or '' when inactive or out of range."""
    st = clean_state((profile or {}).get('force_bond'))
    if st['status'] != 'active' or st['tier'] < 1:
        return ''
    ctx = context if isinstance(context, dict) else {}
    if ctx and not _context_within_bond(st['tier'], ctx):
        return ''
    leader = ctx.get('leader') if isinstance(ctx.get('leader'), dict) else {}
    own = ctx.get('own') if isinstance(ctx.get('own'), dict) else {}
    partner = ' '.join(str(leader.get('name') or 'your bond-mate').split())[:40] or 'your bond-mate'
    nature = 'willingly shared' if st['willing'] else 'forced open'
    lines = [
        f"FORCE-BOND (Tier {st['tier']}, {nature} — live sensory awareness only; never name tiers or numbers aloud)"
    ]
    heading = compass_direction(own.get('pos'), leader.get('pos'))
    loc_line = f"- Location sense: You feel {partner}'s presence " + (
        f'{heading}.' if heading else 'through the Force even when out of sight.'
    )
    lines.append(loc_line)
    if st['tier'] >= 2:
        lines.append(f'- Distant voice: Words between you and {partner} carry cleanly across the bond even apart.')
    if st['tier'] >= 3:
        parts = []
        cond = looks(leader.get('hp'), leader.get('maxhp'))
        if cond and cond != 'unhurt':
            parts.append(f'physically {cond}')
        elif cond == 'unhurt':
            parts.append('steady and unhurt')
        p_align = (ctx.get('partner_alignment') or {}).get('value')
        if type(p_align) is int:
            s_word = side(p_align)
            standing = (
                'pulled toward the light' if s_word == 'light' else
                'shadowed toward the dark' if s_word == 'dark' else
                'balanced between light and dark'
            )
            baseline = prev_align if type(prev_align) is int else st.get('last_partner_align')
            if type(baseline) is int and abs(p_align - baseline) >= 2:
                drift = 'drifting darker' if p_align < baseline else 'drifting lighter'
                standing = f'{standing}, {drift}'
            parts.append(standing)
        losses = [' '.join(str(x).split())[:120] for x in (recent_losses or ()) if str(x or '').strip()]
        if losses:
            parts.append('still carrying recent blows (' + '; '.join(losses[:2]) + ')')
        if parts:
            lines.append(f"- Emotional current: You sense {partner} is " + ', '.join(parts) + '.')
    return '\n'.join(lines)


def distant_voice_note(profile, context=None):
    """Short bracketed cue when Tier >= 2 bond carries the partner's voice beyond close earshot (> 3 m)."""
    st = clean_state((profile or {}).get('force_bond'))
    if st['status'] != 'active' or st['tier'] < 2 or not isinstance(context, dict):
        return ''
    same_area, dist_m = context_distance(context)
    if not same_area or dist_m is None or dist_m <= 3.0:
        return ''
    if not within_bond_distance(st['tier'], dist_m, same_area=True):
        return ''
    partner = ' '.join(str(((context.get('leader') or {}).get('name') or 'your partner')).split())[:40] or 'your partner'
    return f"[Force-Bond: {partner}'s voice carries clearly across the bond even from a distance.]"


def offer_messages(briefing_text, can_do_text='', *, trust=25, partner='', state=None):
    """Build structured prompt asking whether companion accepts forming a Force-Bond."""
    st = clean_state(state)
    partner = partner or 'your partner'
    if trust < HARD_REFUSE_TRUST:
        trust_note = f'Your trust in {partner} is very low ({trust} of 100); refuse letting them bind your mind (`willing`: false).'
    elif trust < CAUTIOUS_TRUST:
        trust_note = (
            f'Your trust in {partner} is guarded ({trust} of 100). Open a Force-Bond only if your shared beliefs '
            'and convictions truly outweigh that hesitation (`willing`: true or false).'
        )
    else:
        trust_note = (
            f'You trust {partner} ({trust} of 100). Decide honestly from your convictions and relationship whether '
            'to share this Force-Bond (`willing`: true or false).'
        )
    prior = (
        'They tried to force a bond on you earlier; you have not forgotten that.'
        if st.get('forced_attempted') else
        'An older Force-Bond between you was severed.'
        if st.get('status') == 'broken' else ''
    )
    system = (
        f'{partner} walks the Force beside you and has just asked to open a Force-Bond between the two of you.\n'
        '- ' + trust_note + '\n'
        + ('- ' + prior + '\n' if prior else '')
        + '- Speak 2 to 3 natural in-world sentences (`reply`), plus a short private `thought`.\n'
        '- Never mention trust numbers, tiers, saves, DCs, or game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content=OFFER_SAID)]


def checkin_messages(briefing_text, can_do_text='', *, trust=25, partner='', state=None):
    """Build structured prompt asking whether companion still consents to the active Force-Bond."""
    st = clean_state(state)
    partner = partner or 'your partner'
    how = 'that you entered together' if st['willing'] else 'that they forced open between you earlier'
    system = (
        f'{partner} is asking honestly how the Force-Bond {how} sits with you right now (tier {st["tier"]}).\n'
        f'- Decide whether you still consent to keeping this bond (`willing`: true) or want to pull back and weaken/break it (`willing`: false).\n'
        + ('- Remember you did not want it forced on you; unless they have truly earned your trust back, say no (`willing`: false).\n'
           if not st['willing'] and trust < 60 else '')
        + '- Speak 1 to 3 honest in-world sentences (`reply`), plus a short private `thought`.\n'
        '- Never mention tiers, saves, DCs, or game mechanics.\n\n'
        + briefing_text
        + ('\n\n' + can_do_text if can_do_text else '')
    )
    return [dict(role='system', content=system), dict(role='user', content=BREAK_CHECKIN_SAID)]


def check_bond_answer(value, *, trust=50, is_offer=True):
    """Validate `BOND_OFFER_SCHEMA` / `BOND_CHECKIN_SCHEMA` response and enforce hard trust floor on offers."""
    if not isinstance(value, dict) or not isinstance(value.get('willing'), bool):
        raise ValueError('invalid Force-Bond answer')
    reply = ' '.join(str(value.get('reply') or '').split())[:420]
    if not reply:
        raise ValueError('empty Force-Bond reply')
    thought = ' '.join(str(value.get('thought') or '').split())[:260]
    willing = bool(value['willing'])
    if is_offer and int(trust if type(trust) is int else 50) < HARD_REFUSE_TRUST:
        willing = False
    return dict(willing=willing, reply=reply, thought=thought)


def insist_exchange(name, reply, player_tag='', hold=60):
    """Conversation follow-up when companion refuses a bond offer, letting player back off or insist once."""
    shown = f'{reply} ({name} pulled back from opening the Force-Bond.)'
    wire = [
        dict(label=FORCE_INSIST_LABEL, line=FORCE_INSIST_SAID),
        dict(label=talking.BACK, line=talking.BACK),
        dict(label=talking.LEAVE, line=talking.LEAVE, end=True),
    ]
    rows = [
        dict(kind='bond_insist'),
        dict(kind='back'),
        dict(kind='leave'),
    ]
    return dict(line=shown[:580], playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def manage_exchange(name, state, player_tag='', hold=60):
    """Conversation sub-screen (`<= 7` rows) to inspect, check in on, or sever an active Force-Bond."""
    st = clean_state(state)
    view = panel_view(st)
    kind_word = 'willingly shared' if st['willing'] else 'forced open'
    next_note = (
        f" Progress toward next tier: {int(st['minutes_together'])}/{int(view['next_tier_minutes'])} min."
        if view['next_tier_minutes'] else
        ' (Maximum cleared Phase 1 tier reached; combat tiers wait for later.)'
    )
    line = (
        f"(Force-Bond with {name}: Tier {st['tier']} — {kind_word}, reach {view['distance']}.{next_note})"
    )
    wire = [
        dict(label=BREAK_CHECKIN_LABEL, line=BREAK_CHECKIN_SAID),
        dict(label=BREAK_SEVER_LABEL, line=BREAK_SEVER_SAID),
        dict(label=talking.BACK, line=talking.BACK),
        dict(label=talking.LEAVE, line=talking.LEAVE, end=True),
    ]
    rows = [
        dict(kind='bond_checkin'),
        dict(kind='bond_sever'),
        dict(kind='back'),
        dict(kind='leave'),
    ]
    return dict(line=line[:580], playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def peer_has_active_bond(ctrl):
    """True when another companion in `ctrl.company` already holds an active Force-Bond."""
    comp = getattr(ctrl, 'company', None)
    if comp is None or not hasattr(comp, 'controllers'):
        return False
    for peer in comp.controllers():
        if peer is ctrl:
            continue
        p_st = clean_state(peer.profile.snapshot().get('force_bond'))
        if p_st['status'] == 'active':
            return True
    return False


def extra_talk_rows(ctrl):
    """Contextual Force-Bond offer or management row for `_talk_extra_rows`."""
    ctx = ctrl.state.get('context') or {}
    prof = ctrl.profile.snapshot()
    place = getattr(ctrl.bridge, 'last_place', None) or {}
    own = ctx.get('own_sheet')
    if can_offer_bond(prof, own, place, active_peer_bond=peer_has_active_bond(ctrl)):
        return [(dict(label=OFFER_LABEL, line=OFFER_SAID), dict(kind='bond_offer', line=OFFER_SAID))]
    if can_manage_bond(prof, own, place):
        return [(dict(label=MANAGE_LABEL, line=MANAGE_SAID), dict(kind='bond_manage_menu'))]
    return []


def _show_or_say(ctrl, shown, *, inner=None, spoken=None):
    last_opts = (getattr(ctrl, 'talk_last', None) or ('', []))[1]
    if ctrl.talk and ctrl.talk.get('phase') == 'answering' and ctrl._show_exchange(shown, last_opts, inner=inner, spoken=spoken):
        return
    if getattr(ctrl.bridge, 'guest', None):
        ctrl._say(shown, inner=inner)


def handle_talk_choice(ctrl, done, context):
    """Handle `bond_*` conversation row selections on `Controller`. Returns True if handled."""
    kind = done.get('kind')
    if kind not in ('bond_offer', 'bond_insist', 'bond_manage_menu', 'bond_checkin', 'bond_sever'):
        return False
    prof = ctrl.profile.snapshot()
    stats = (ctrl.bridge.player_stats() if hasattr(ctrl.bridge, 'player_stats') else None) or {}
    ptag = stats.get('tag', '')
    partner = ctrl._partner_name()
    place = getattr(ctrl.bridge, 'last_place', None) or {}
    own = (context or {}).get('own_sheet')
    st = clean_state(prof.get('force_bond'))

    if kind == 'bond_manage_menu':
        spec, rows = manage_exchange(prof['name'], st, ptag)
        ctrl._show_talk_spec(spec, rows, phase='choosing')
        return True

    if kind == 'bond_sever':
        nxt, res = weaken_or_break(st, full_sever=True, played=_safe_int(prof.get('played'), 0, minimum=0))
        ctrl.profile.set_force_bond(nxt)
        rec = f"{partner} and {prof['name']} released their Force-Bond (was Tier {res['was_tier']})."
        try:
            ctrl._memory().append('noted', rec, how='lived', module=(context or {}).get('module') or '')
        except Exception:
            pass
        ctrl._tell(f"Force-Bond with {prof['name']} severed.")
        ctrl._set(last_action=rec, error='')
        last = getattr(ctrl, 'talk_last', None)
        if not (last and ctrl._show_exchange(*last)):
            ctrl._talk_over()
        return True

    if kind == 'bond_insist':
        if st.get('forced_attempted'):
            msg = f'You already tried forcing the Force-Bond with {prof["name"]}.'
            ctrl._tell(msg)
            ctrl._set(last_action=msg, error='')
            last = getattr(ctrl, 'talk_last', None)
            if not (last and ctrl._show_exchange(*last)):
                ctrl._talk_over()
            return True
        if hasattr(ctrl.bridge, 'shift_player_alignment'):
            try:
                ctrl.bridge.shift_player_alignment(FORCED_DARK_SHIFT)
            except Exception:
                pass
        cause = f'You forced a Force-Bond attempt on {prof["name"]}: "{FORCE_INSIST_SAID}"'
        ctrl.profile.move_bond('trust', -FORCED_MIND_STEP, cause)
        ctrl.profile.hold_score(f'Forced a Force-Bond against {prof["name"]}\'s will.')
        dc = player_force_dc(stats, place)
        rng = getattr(ctrl, 'bond_rng', None)
        save = roll_forced_bond(dc, own, rng=rng)
        played = _safe_int(prof.get('played'), 0, minimum=0)
        p_align = (context or {}).get('partner_alignment', {}).get('value')
        if save['resisted']:
            nxt = clean_state(st)
            nxt['forced_attempted'] = True
            nxt['forced_resisted'] = True
            ctrl.profile.set_force_bond(nxt)
            reply = 'No! Get out of my head!'
            rec = (
                f"{partner} tried to force a Force-Bond on {prof['name']} (Will {save['total']} vs DC {save['dc']}), "
                f"and {prof['name']} resisted it."
            )
            bar = f"{prof['name']} resisted the forced Force-Bond."
        else:
            nxt = form_bond(st, willing=False, played=played, partner_align=p_align)
            ctrl.profile.set_force_bond(nxt)
            reply = 'Stop — I can feel you inside my thoughts now, whether I wanted it or not.'
            rec = (
                f"{partner} forced a Tier 1 Force-Bond open with {prof['name']} against their will "
                f"(Will {save['total']} vs DC {save['dc']})."
            )
            bar = f"Forced Tier 1 Force-Bond opened with {prof['name']} (-10 alignment)."
        try:
            ctrl._memory().append('noted', rec, how='lived', module=(context or {}).get('module') or '')
        except Exception:
            pass
        ctrl._tell(bar)
        ctrl._set(last_action=rec, error='')
        last_opts = (getattr(ctrl, 'talk_last', None) or ('', []))[1]
        if ctrl.talk and ctrl._show_exchange(reply, last_opts, spoken=reply):
            return True
        if getattr(ctrl.bridge, 'guest', None):
            ctrl._say(reply)
        return True

    if ctrl.pending:
        return True

    client = ctrl.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

    if kind == 'bond_offer':
        def ask_offer():
            if client is not None and hasattr(client, 'force_bond_offer'):
                return client.force_bond_offer(prof, own=own, partner=partner)
            trust = _safe_int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'), dict) else 25, 25)
            willing = trust >= CAUTIOUS_TRUST
            reply = (
                'All right. Quiet your breath and let me reach back — I can feel where you are.'
                if willing else
                'Not like that. A Force-Bond goes straight into someone\'s mind, and I am not ready to hand that over.'
            )
            return dict(willing=willing, reply=reply, thought='')

        ctrl.talk = dict(phase='answering')
        fut = ctrl.executor.submit(ask_offer)
        ctrl.pending = (fut, ctrl.epoch, ('bond_offer', dict(line=OFFER_SAID, context=dict(context or {}))))
        ctrl.last_think = time.monotonic()
        ctrl._set(busy=True, error='', last_action=f'Asking {prof["name"]} to share a Force-Bond.')
        return True

    if kind == 'bond_checkin':
        def ask_checkin():
            if client is not None and hasattr(client, 'force_bond_checkin'):
                return client.force_bond_checkin(prof, own=own, partner=partner)
            trust = _safe_int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'), dict) else 25, 25)
            willing = bool(st['willing'] and trust >= HARD_REFUSE_TRUST) or trust >= 60
            reply = (
                'It sits steady. Knowing where you stand keeps both of us sharp.'
                if willing else
                'Truthfully, I want space in my own head again — let us pull the bond back.'
            )
            return dict(willing=willing, reply=reply, thought='')

        ctrl.talk = dict(phase='answering')
        fut = ctrl.executor.submit(ask_checkin)
        ctrl.pending = (fut, ctrl.epoch, ('bond_checkin', dict(line=BREAK_CHECKIN_SAID, context=dict(context or {}))))
        ctrl.last_think = time.monotonic()
        ctrl._set(busy=True, error='', last_action=f'Checking where the Force-Bond sits with {prof["name"]}.')
        return True

    return False


def finish_pending(ctrl, kind, future, epoch, meta):
    """Complete async `'bond_offer'` or `'bond_checkin'` on `Controller`."""
    if epoch != ctrl.epoch or ctrl.state['mode'] != 'player2':
        ctrl._talk_over()
        return
    try:
        ans = future.result()
    except Exception as error:
        ctrl._talk_over()
        ctrl._set(last_action='The Force-Bond step could not be completed: ' + str(error)[:120])
        return
    prof = ctrl.profile.snapshot()
    ctx = meta.get('context') or ctrl.state.get('context') or {}
    partner = ctrl._partner_name()
    st = clean_state(prof.get('force_bond'))
    inner = dict(thought=ans['thought'], landed='unmoved', trust='same') if ans.get('thought') else None

    if kind == 'bond_offer':
        ctrl.profile.record_turn(meta.get('line') or OFFER_SAID, ans['reply'], [], None, inner, where=ctrl._where())
        if ans.get('willing'):
            p_align = (ctx.get('partner_alignment') or {}).get('value')
            nxt = form_bond(st, willing=True, played=_safe_int(prof.get('played'), 0, minimum=0), partner_align=p_align)
            ctrl.profile.set_force_bond(nxt)
            rec = f"{prof['name']} willingly opened a Tier 1 Force-Bond with {partner}."
            try:
                ctrl._memory().append('noted', rec, how='lived', module=ctx.get('module') or '')
            except Exception:
                pass
            ctrl._tell(f"Force-Bond opened with {prof['name']} (Tier 1).")
            ctrl._set(last_action=rec, error='')
            shown = f"{ans['reply']} (Force-Bond Tier 1 opened — you can sense each other within 3 m.)"
            _show_or_say(ctrl, shown, inner=inner, spoken=ans['reply'])
            return

        rec = f"{prof['name']} declined {partner}'s Force-Bond offer."
        try:
            ctrl._memory().append('noted', rec, how='saw', module=ctx.get('module') or '')
        except Exception:
            pass
        ctrl._tell(f"{prof['name']} declined the Force-Bond.")
        ctrl._set(last_action=rec, error='')
        if not st.get('forced_attempted') and ctrl.talk and ctrl.talk.get('phase') == 'answering':
            stats = (ctrl.bridge.player_stats() if hasattr(ctrl.bridge, 'player_stats') else None) or {}
            spec, rows = insist_exchange(prof['name'], ans['reply'], stats.get('tag', ''))
            if ctrl._show_talk_spec(spec, rows, phase='choosing'):
                return
        _show_or_say(ctrl, ans['reply'], inner=inner, spoken=ans['reply'])
        return

    if kind == 'bond_checkin':
        ctrl.profile.record_turn(meta.get('line') or BREAK_CHECKIN_SAID, ans['reply'], [], None, inner, where=ctrl._where())
        if ans.get('willing'):
            rec = f"{prof['name']} chose to keep the Tier {st['tier']} Force-Bond with {partner}."
            ctrl._tell(f"Force-Bond with {prof['name']} holds at Tier {st['tier']}.")
            ctrl._set(last_action=rec, error='')
            _show_or_say(ctrl, ans['reply'], inner=inner, spoken=ans['reply'])
            return
        save = roll_break_save(st['tier'], ctx.get('own_sheet'), rng=getattr(ctrl, 'bond_rng', None))
        if save['broke']:
            nxt, res = weaken_or_break(st, full_sever=False, played=_safe_int(prof.get('played'), 0, minimum=0))
            ctrl.profile.set_force_bond(nxt)
            if res['broken']:
                rec = f"{prof['name']} broke free of the Force-Bond with {partner} (Will {save['total']} vs DC {save['dc']})."
                bar = f"Force-Bond with {prof['name']} broke."
                note = f" (Force-Bond broken — Will {save['total']} vs DC {save['dc']}.)"
            else:
                rec = (
                    f"{prof['name']} weakened the Force-Bond with {partner} from Tier {res['was_tier']} to "
                    f"Tier {res['tier']} (Will {save['total']} vs DC {save['dc']})."
                )
                bar = f"Force-Bond weakened to Tier {res['tier']}."
                note = f" (Force-Bond weakened to Tier {res['tier']} — Will {save['total']} vs DC {save['dc']}.)"
        else:
            rec = f"{prof['name']} wanted to pull back, but the Force-Bond held at Tier {st['tier']} (Will {save['total']} vs DC {save['dc']})."
            bar = f"Force-Bond held at Tier {st['tier']}."
            note = f" (The bond held at Tier {st['tier']}.)"
        try:
            ctrl._memory().append('noted', rec, how='lived', module=ctx.get('module') or '')
        except Exception:
            pass
        ctrl._tell(bar)
        ctrl._set(last_action=rec, error='')
        _show_or_say(ctrl, ans['reply'] + note, inner=inner, spoken=ans['reply'])


def tick_bond_progress(ctrl, delta_seconds, context=None, *, minutes_per_week=DEFAULT_MINUTES_PER_WEEK):
    """Advance active Force-Bond progress from `Controller._play_clock` and notify on tier-up."""
    dt = _safe_float(delta_seconds, 0.0)
    if dt <= 0.0:
        return None
    prof = ctrl.profile.snapshot()
    st = clean_state(prof.get('force_bond'))
    if st['status'] != 'active' or st['tier'] < 1:
        return None
    ctx = context if isinstance(context, dict) else {}
    p_align = (ctx.get('partner_alignment') or {}).get('value')
    if type(p_align) is int and st.get('last_partner_align') is None:
        st['last_partner_align'] = p_align
    trust = _safe_int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'), dict) else 25, 25)
    band_now = loyalty.band(trust)
    within = _context_within_bond(st['tier'], ctx)
    nxt, res = progress(
        st,
        dt / 60.0,
        band_now,
        within_distance=within,
        minutes_per_week=minutes_per_week,
        played=_safe_int(prof.get('played'), 0, minimum=0),
    )
    if type(p_align) is int and nxt['last_partner_align'] is None:
        nxt['last_partner_align'] = p_align
    if nxt != clean_state(prof.get('force_bond')):
        ctrl.profile.set_force_bond(nxt)
    if res.get('advanced'):
        partner = ctrl._partner_name()
        desc = tier_effects(res['tier'])
        reach = (
            f"{desc['distance']:g} m"
            if isinstance(desc['distance'], (int, float)) else str(desc['distance'])
        )
        rec = (
            f"Time beside {partner} deepened {prof['name']}'s Force-Bond to Tier {res['tier']} (reach {reach})."
        )
        try:
            ctrl._memory().append('noted', rec, how='lived', module=ctx.get('module') or '')
        except Exception:
            pass
        ctrl._tell(f"Force-Bond with {prof['name']} deepened to Tier {res['tier']} ({reach}).")
        ctrl._set(last_action=rec)
    return res
