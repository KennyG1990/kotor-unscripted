"""SW5e Destiny and Destiny Points for Persistent Galaxy Characters (`PROG-2` / `#202`).

Implements host-authoritative Destiny tracking grounded deterministically in
`STORY-1` chronicle deeds (`story_director.record_deed`):
  - One Destiny Point max per player character (no stockpile; companions excluded).
  - Toward-destiny deeds clear an active Enemy Point first, or award a Destiny Point.
  - Away-from-destiny deeds remove the point, or grant the Enemy one advantage point.
  - Spending (self advantage, enemy disadvantage, ally intercept <= 1.5m, or +10 FP for
    Force users) locks a 6 s single-spend window persisted across reconnects.
  - Final Destiny keeps the point unspent across round-paced uses during the climactic
    encounter and fulfills permanently once (`reward_applied=True` survives restarts).

Pure-Python Phase 1 works immediately; `engine_op_args()` shapes the Phase 2
`coopsandbox destiny <who> <point 0|1> <enemy 0|1> <final 0|1>` wire call.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import time


DESTINY_UNLOCK_LEVEL = 3
SPEND_WINDOW_SEC = 6.0
FINAL_ROUND_COOLDOWN_SEC = 3.0
ALLY_REACH_M = 1.5
FORCE_POINTS_SPEND_GAIN = 10
VALID_SPEND_MODES = ('self', 'enemy', 'ally', 'force_points')


@dataclass(frozen=True)
class DestinySpec:
    destiny_id: str
    name: str
    selectable: bool
    reward_kind: str
    reward_summary: str
    reward_stats: tuple[tuple[str, int], ...]
    toward_deeds: frozenset[str]
    away_deeds: frozenset[str]
    blurb: str
    held_reason: str = ''


DESTINIES: tuple[DestinySpec, ...] = (
    DestinySpec(
        destiny_id='champion',
        name='Champion',
        selectable=True,
        reward_kind='ability',
        reward_summary='+2 Charisma',
        reward_stats=(('cha', 2),),
        toward_deeds=frozenset({'peace_brokered', 'righteous_conviction', 'faction_inducted', 'light_cleanse'}),
        away_deeds=frozenset({'bribed', 'false_verdict', 'faction_defected', 'dark_siphon'}),
        blurb='Stand openly for justice, oaths, and brokered peace across contested worlds.',
    ),
    DestinySpec(
        destiny_id='corruption',
        name='Corruption',
        selectable=True,
        reward_kind='ability_pair',
        reward_summary='+1 to two abilities (STR, CHA)',
        reward_stats=(('str', 1), ('cha', 1)),
        toward_deeds=frozenset({'dark_siphon', 'bribed', 'false_verdict', 'executed_thief', 'faction_defected'}),
        away_deeds=frozenset({'light_cleanse', 'spared_thief', 'peace_brokered', 'righteous_conviction'}),
        blurb='Seize leverage through ruthless verdicts, dark siphons, and broken oaths.',
    ),
    DestinySpec(
        destiny_id='destruction',
        name='Destruction',
        selectable=True,
        reward_kind='ability',
        reward_summary='+2 to one ability (STR)',
        reward_stats=(('str', 2),),
        toward_deeds=frozenset({'nemesis_defeated', 'executed_thief', 'bounty_execution', 'cull_hunt'}),
        away_deeds=frozenset({'spared_thief', 'peace_brokered', 'buyoff_thief'}),
        blurb='Crush threats decisively on the hunt and finish every rival feud in blood.',
    ),
    DestinySpec(
        destiny_id='education',
        name='Education',
        selectable=True,
        reward_kind='skill_proficiency',
        reward_summary='Proficiency bonus on one skill',
        reward_stats=(),
        toward_deeds=frozenset({'dark_nexus_purification', 'murder_investigation', 'droid_repair_fetch', 'meaningful_quest'}),
        away_deeds=frozenset({'false_verdict', 'bribed'}),
        blurb='Uncover hidden forensics, lost Force lore, and technical truths.',
    ),
    DestinySpec(
        destiny_id='redemption',
        name='Redemption',
        selectable=True,
        reward_kind='ability',
        reward_summary='+2 Wisdom',
        reward_stats=(('wis', 2),),
        toward_deeds=frozenset({'spared_thief', 'light_cleanse', 'peace_brokered', 'righteous_conviction'}),
        away_deeds=frozenset({'dark_siphon', 'executed_thief', 'bribed', 'false_verdict'}),
        blurb='Choose mercy over vengeance and cleanse scars left behind by earlier conflict.',
    ),
    # Held back per #182 ruling #5 until STORY-1 records matching deed kinds:
    DestinySpec(
        destiny_id='discovery',
        name='Discovery',
        selectable=False,
        reward_kind='all_saves',
        reward_summary='+1 to all saves',
        reward_stats=(('all_saves', 1),),
        toward_deeds=frozenset(),
        away_deeds=frozenset(),
        blurb='Held awaiting STORY-1 exploration discovery deeds.',
        held_reason='awaiting_story1_deed_kind',
    ),
    DestinySpec(
        destiny_id='liberation',
        name='Liberation',
        selectable=False,
        reward_kind='all_saves',
        reward_summary='+1 to all saves',
        reward_stats=(('all_saves', 1),),
        toward_deeds=frozenset(),
        away_deeds=frozenset(),
        blurb='Held awaiting STORY-1 liberation deed kinds.',
        held_reason='awaiting_story1_deed_kind',
    ),
    DestinySpec(
        destiny_id='rescue',
        name='Rescue',
        selectable=False,
        reward_kind='ability_pair',
        reward_summary='+1 to two abilities (CON, WIS)',
        reward_stats=(('con', 1), ('wis', 1)),
        toward_deeds=frozenset(),
        away_deeds=frozenset(),
        blurb='Held awaiting STORY-1 rescue deed kinds.',
        held_reason='awaiting_story1_deed_kind',
    ),
)

DESTINY_BY_ID: dict[str, DestinySpec] = {d.destiny_id: d for d in DESTINIES}
ACTIVE_DESTINIES: tuple[DestinySpec, ...] = tuple(d for d in DESTINIES if d.selectable)


def resolve_destiny(query: str) -> DestinySpec | None:
    """Resolve a Destiny id or display name (case/hyphen/space insensitive)."""
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in DESTINY_BY_ID:
        return DESTINY_BY_ID[clean]
    for spec in DESTINIES:
        if spec.name.lower().replace('-', '_').replace(' ', '_') == clean:
            return spec
    return None


def _safe_int(val, default: int = 0, *, minimum: int | None = None, maximum: int | None = None) -> int:
    """Coerce numeric inputs to finite int, rejecting bool, None, NaN, and Inf."""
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


def _safe_float(val, default: float = 0.0, *, minimum: float | None = None, maximum: float | None = None) -> float:
    """Coerce numeric inputs to finite float, rejecting bool, None, NaN, and Inf."""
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


def _destiny_dict(prec) -> dict | None:
    """Return `prec['destiny']` only when both `prec` and its sub-record are dicts."""
    if not isinstance(prec, dict):
        return None
    st = prec.get('destiny')
    return st if isinstance(st, dict) else None


def default_state() -> dict:
    """Fresh persistent `prec['destiny']` sub-record."""
    return {
        'id': '',
        'secret': False,
        'revealed': False,
        'point': False,
        'enemy_point': False,
        'final': False,
        'fulfilled': False,
        'reward_applied': False,
        'reward_choice': '',
        'toward_count': 0,
        'away_count': 0,
        'window_until': 0.0,
        'window_mode': '',
        'last_final_spend_at': 0.0,
        'engine_reward_applied': False,
    }


def ensure_destiny_fields(prec: dict) -> dict:
    """Non-destructively backfill missing Destiny keys and self-heal corrupt numeric/type fields."""
    if not isinstance(prec, dict):
        return default_state()
    st = prec.get('destiny')
    if not isinstance(st, dict):
        st = default_state()
        prec['destiny'] = st
        return st
    for key, val in default_state().items():
        st.setdefault(key, val)
    for key in ('id', 'reward_choice', 'window_mode'):
        v = st.get(key)
        st[key] = v if isinstance(v, str) else ('' if v is None else str(v))
    for key in ('secret', 'revealed', 'point', 'enemy_point', 'final', 'fulfilled', 'reward_applied', 'engine_reward_applied'):
        st[key] = bool(st.get(key))
    st['toward_count'] = _safe_int(st.get('toward_count'), 0, minimum=0)
    st['away_count'] = _safe_int(st.get('away_count'), 0, minimum=0)
    st['window_until'] = _safe_float(st.get('window_until'), 0.0, minimum=0.0)
    st['last_final_spend_at'] = _safe_float(st.get('last_final_spend_at'), 0.0, minimum=0.0)
    return st


def deed_effect(destiny_id: str, deed_kind: str, outcome: str = '') -> str:
    """Return `'toward'`, `'away'`, or `'none'` for a `STORY-1` deed against `destiny_id`."""
    spec = resolve_destiny(destiny_id)
    if spec is None or not spec.selectable:
        return 'none'
    kind_low = str(deed_kind or '').strip().lower()
    out_low = str(outcome or '').strip().lower()
    if kind_low and kind_low in spec.toward_deeds:
        return 'toward'
    if kind_low and kind_low in spec.away_deeds:
        return 'away'
    if out_low and out_low in spec.toward_deeds:
        return 'toward'
    if out_low and out_low in spec.away_deeds:
        return 'away'
    return 'none'


def choose_destiny(
    prec: dict,
    destiny_id: str,
    *,
    level: int = DESTINY_UNLOCK_LEVEL,
    is_companion: bool = False,
    guest_origin: bool = False,
    secret: bool = False,
    reward_choice: str = '',
) -> dict:
    """Host-authoritatively bind a player character (Lv 3+) to an active SW5e Destiny."""
    if is_companion:
        return {'ok': False, 'reason': 'companion_disallowed', 'message': 'Companions do not carry a player Destiny.'}
    if guest_origin:
        return {'ok': False, 'reason': 'guest_disallowed', 'message': 'Only the authoritative server may set a Destiny.'}
    if not isinstance(prec, dict):
        return {'ok': False, 'reason': 'invalid_player', 'message': 'Player record missing.'}
    lvl = _safe_int(level, 1, minimum=1)
    if lvl < DESTINY_UNLOCK_LEVEL:
        return {
            'ok': False,
            'reason': 'level_too_low',
            'message': f'Reach Level {DESTINY_UNLOCK_LEVEL} before choosing a Destiny (currently Lv {lvl}).',
        }
    st = ensure_destiny_fields(prec)
    if st.get('id'):
        cur_spec = resolve_destiny(st['id'])
        cur_lbl = 'Secret Destiny' if (st.get('secret') and not st.get('revealed')) else (cur_spec.name if cur_spec else st['id'])
        return {'ok': False, 'reason': 'already_chosen', 'message': f'Destiny is already set ({cur_lbl}).'}

    spec = resolve_destiny(destiny_id)
    if spec is None:
        return {'ok': False, 'reason': 'unknown_destiny', 'message': f"Unknown destiny '{destiny_id}'."}
    if not spec.selectable:
        return {
            'ok': False,
            'reason': spec.held_reason or 'destiny_unavailable',
            'message': f"{spec.name} is not selectable yet ({spec.held_reason or 'awaiting matching deed kind'}).",
        }

    st['id'] = spec.destiny_id
    st['secret'] = bool(secret)
    st['revealed'] = not bool(secret)
    st['reward_choice'] = str(reward_choice or '').strip()
    label = 'Secret Destiny (guided by Story Director)' if st['secret'] else f"{spec.name} ({spec.reward_summary})"
    return {
        'ok': True,
        'destiny': spec,
        'state': st,
        'message': f'Destiny bound: {label}.',
    }


def assign_secret_destiny(
    prec: dict,
    *,
    level: int = DESTINY_UNLOCK_LEVEL,
    is_companion: bool = False,
    guest_origin: bool = False,
) -> dict:
    """Deterministically assign one of the 5 active destinies as a secret arc."""
    if is_companion:
        return {'ok': False, 'reason': 'companion_disallowed', 'message': 'Companions do not carry a player Destiny.'}
    if guest_origin:
        return {'ok': False, 'reason': 'guest_disallowed', 'message': 'Only the authoritative server may set a Destiny.'}
    if not isinstance(prec, dict):
        return {'ok': False, 'reason': 'invalid_player', 'message': 'Player record missing.'}
    lvl = _safe_int(level, 1, minimum=1)
    if lvl < DESTINY_UNLOCK_LEVEL:
        return {
            'ok': False,
            'reason': 'level_too_low',
            'message': f'Reach Level {DESTINY_UNLOCK_LEVEL} before choosing a Destiny (currently Lv {lvl}).',
        }
    st = ensure_destiny_fields(prec)
    if st.get('id'):
        return choose_destiny(prec, st['id'], level=lvl, secret=True)

    ch = prec.get('chronicle') if isinstance(prec.get('chronicle'), dict) else {}
    traits = ch.get('traits') if isinstance(ch.get('traits'), dict) else {}
    align = _safe_int(prec.get('alignment'), 50, minimum=0, maximum=100)
    bg = str(prec.get('background') or '').strip().lower()

    scores = {
        'champion': float(_safe_int(traits.get('honorable'), 0) + _safe_int(traits.get('diplomat'), 0))
        + (3.0 if align >= 60 else 0.0)
        + (2.0 if bg in ('soldier', 'noble') else 0.0),
        'corruption': float(_safe_int(traits.get('corrupt'), 0) + _safe_int(traits.get('ruthless'), 0))
        + (3.5 if align <= 35 else 0.0)
        + (2.0 if bg in ('sith', 'criminal', 'smuggler') else 0.0),
        'destruction': float(_safe_int(traits.get('hunter'), 0) + _safe_int(traits.get('ruthless'), 0))
        + (2.5 if bg in ('bounty_hunter', 'mandalorian') else 0.0),
        'education': float(_safe_int(traits.get('scholar'), 0) * 1.5)
        + (2.5 if bg in ('scientist', 'spacer') else 0.0),
        'redemption': float(_safe_int(traits.get('merciful'), 0) + _safe_int(traits.get('defector'), 0))
        + (2.5 if bg in ('jedi', 'force_adept', 'urchin', 'insurgent') else 0.0)
        + (1.5 if align >= 55 else 0.0),
    }
    best_id = max(ACTIVE_DESTINIES, key=lambda d: scores.get(d.destiny_id, 0.0)).destiny_id
    return choose_destiny(prec, best_id, level=lvl, secret=True)


def award(
    prec: dict,
    *,
    is_companion: bool = False,
    guest_origin: bool = False,
    companion_moment: bool = False,
) -> dict:
    """Grant Destiny progress toward a single held point (clearing Enemy Point first)."""
    if is_companion:
        return {'ok': False, 'changed': False, 'reason': 'companion_disallowed'}
    if guest_origin:
        return {'ok': False, 'changed': False, 'reason': 'guest_disallowed'}
    if companion_moment:
        return {'ok': False, 'changed': False, 'reason': 'companion_moment_disallowed'}
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': True, 'changed': False, 'action': 'no_destiny'}

    st = ensure_destiny_fields(prec)
    if st.get('fulfilled'):
        return {'ok': True, 'changed': False, 'action': 'already_fulfilled', 'state': st}

    st['toward_count'] = _safe_int(st.get('toward_count'), 0, minimum=0) + 1
    if st.get('enemy_point'):
        st['enemy_point'] = False
        action = 'cleared_enemy_point'
    elif not st.get('point'):
        st['point'] = True
        action = 'awarded_point'
    else:
        action = 'already_held'

    revealed_now = False
    if st.get('secret') and not st.get('revealed') and st['toward_count'] >= 2:
        st['revealed'] = True
        revealed_now = True

    return {
        'ok': True,
        'changed': True,
        'action': action,
        'revealed_now': revealed_now,
        'state': st,
    }


def penalise(
    prec: dict,
    *,
    is_companion: bool = False,
    guest_origin: bool = False,
) -> dict:
    """Penalise an away-from-destiny deed: lose held point, or grant Enemy Point."""
    if is_companion:
        return {'ok': False, 'changed': False, 'reason': 'companion_disallowed'}
    if guest_origin:
        return {'ok': False, 'changed': False, 'reason': 'guest_disallowed'}
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': True, 'changed': False, 'action': 'no_destiny'}

    st = ensure_destiny_fields(prec)
    if st.get('fulfilled'):
        return {'ok': True, 'changed': False, 'action': 'already_fulfilled', 'state': st}

    st['away_count'] = _safe_int(st.get('away_count'), 0, minimum=0) + 1
    if st.get('point'):
        st['point'] = False
        action = 'lost_point'
    elif not st.get('enemy_point'):
        st['enemy_point'] = True
        action = 'enemy_gained_point'
    else:
        action = 'enemy_already_held'

    return {'ok': True, 'changed': True, 'action': action, 'state': st}


def consume_enemy_point(prec: dict) -> bool:
    """Clear an active Enemy Point after a hostile attack consumes its advantage."""
    if not isinstance(prec, dict):
        return False
    st = prec.get('destiny')
    if isinstance(st, dict) and st.get('enemy_point'):
        st['enemy_point'] = False
        return True
    return False


def begin_final(prec: dict) -> dict:
    """Activate climactic Final Destiny (point stays unspent across round-paced uses)."""
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': False, 'reason': 'no_destiny'}
    st = ensure_destiny_fields(prec)
    if st.get('fulfilled'):
        return {'ok': False, 'reason': 'already_fulfilled', 'state': st}
    st['final'] = True
    st['revealed'] = True
    return {'ok': True, 'state': st}


def fulfil(prec: dict, *, reward_choice: str = '') -> dict:
    """Permanently fulfil Destiny and latch its one-time permanent reward flag."""
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': False, 'applied_now': False, 'reason': 'no_destiny'}
    st = ensure_destiny_fields(prec)
    spec = resolve_destiny(st['id'])
    if st.get('fulfilled') and st.get('reward_applied'):
        return {
            'ok': True,
            'applied_now': False,
            'already_fulfilled': True,
            'destiny': spec,
            'state': st,
        }
    st['fulfilled'] = True
    st['final'] = False
    st['revealed'] = True
    if reward_choice and not st.get('reward_choice'):
        st['reward_choice'] = str(reward_choice).strip()
    applied_now = not bool(st.get('reward_applied'))
    st['reward_applied'] = True
    return {
        'ok': True,
        'applied_now': applied_now,
        'already_fulfilled': False,
        'destiny': spec,
        'state': st,
    }


def apply_deed_to_player(
    prec: dict,
    deed_kind: str,
    outcome: str = '',
    *,
    is_companion: bool = False,
    companion_moment: bool = False,
) -> dict:
    """Update a player's Destiny from a recorded `STORY-1` deed without mutating unchosen records."""
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'changed': False, 'effect': 'none'}
    if is_companion or companion_moment:
        return {
            'changed': False,
            'effect': 'ignored',
            'reason': 'companion_moment_disallowed' if companion_moment else 'companion_disallowed',
        }
    st = ensure_destiny_fields(prec)
    eff = deed_effect(st['id'], deed_kind, outcome)
    out: dict = {'changed': False, 'effect': eff}
    if eff == 'toward':
        aw = award(prec)
        out['changed'] = bool(aw.get('changed'))
        out['award'] = aw
    elif eff == 'away':
        pn = penalise(prec)
        out['changed'] = bool(pn.get('changed'))
        out['penalise'] = pn
    if st.get('final') and not st.get('fulfilled') and str(deed_kind or '').strip().lower() == 'nemesis_defeated':
        out['fulfilled'] = fulfil(prec)
        out['changed'] = True
    return out


def spend(
    prec: dict,
    mode: str,
    *,
    now: float | None = None,
    is_companion: bool = False,
    guest_origin: bool = False,
    target_alive: bool = True,
    ally_distance_m: float = 0.0,
    is_force_user: bool = False,
) -> dict:
    """Host-authoritatively spend a Destiny Point under the 6 s single-spend window."""
    if is_companion:
        return {'ok': False, 'reason': 'companion_disallowed', 'message': 'Companions cannot spend Destiny Points.'}
    if guest_origin:
        return {'ok': False, 'reason': 'guest_disallowed', 'message': 'Guests cannot spend Destiny Points directly.'}
    m = str(mode or '').strip().lower()
    if m not in VALID_SPEND_MODES:
        return {'ok': False, 'reason': 'unknown_spend_mode', 'message': f"Unknown Destiny spend mode '{mode}'."}
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': False, 'reason': 'no_destiny', 'message': 'No Destiny selected.'}

    if now is not None:
        ts = _safe_float(now, math.nan)
        if not math.isfinite(ts):
            return {'ok': False, 'reason': 'invalid_timestamp', 'message': 'Invalid clock timestamp.'}
    else:
        ts = float(time.monotonic())

    st = ensure_destiny_fields(prec)
    window_until = _safe_float(st.get('window_until'), 0.0, minimum=0.0)
    if ts < window_until:
        return {
            'ok': False,
            'reason': 'window_active',
            'window_until': window_until,
            'message': 'Destiny spend window already active (6 s cooldown).',
        }

    # Check mode validity BEFORE checking or consuming the point so failures keep the point intact.
    if m == 'ally':
        if not target_alive:
            return {'ok': False, 'reason': 'ally_dead', 'message': 'Cannot intercept for a downed ally (point kept).'}
        reach = _safe_float(ally_distance_m, math.nan)
        if not math.isfinite(reach) or reach < 0.0 or reach > ALLY_REACH_M:
            return {
                'ok': False,
                'reason': 'ally_out_of_reach',
                'message': f'Ally is beyond {ALLY_REACH_M:.1f} m reach (point kept).',
            }
    elif m == 'force_points':
        if not (is_force_user or prec.get('awakened')):
            return {
                'ok': False,
                'reason': 'not_force_user',
                'message': 'Only Force-sensitive characters can channel 10 FP (point kept).',
            }

    in_final = bool(st.get('final') and not st.get('fulfilled'))
    if in_final:
        last_final = _safe_float(st.get('last_final_spend_at'), 0.0, minimum=0.0)
        if last_final > 0.0 and (ts - last_final) < FINAL_ROUND_COOLDOWN_SEC:
            return {
                'ok': False,
                'reason': 'final_round_cooldown',
                'message': 'Final Destiny surge can trigger at most once per round.',
            }
        point_consumed = False
        st['last_final_spend_at'] = ts if ts > 0.0 else 1e-6
    else:
        if not st.get('point'):
            return {'ok': False, 'reason': 'no_destiny_point', 'message': 'No Destiny Point ready to spend.'}
        st['point'] = False
        point_consumed = True

    st['window_until'] = ts + SPEND_WINDOW_SEC
    st['window_mode'] = m
    fp_gain = FORCE_POINTS_SPEND_GAIN if m == 'force_points' else 0
    mode_labels = {
        'self': 'Advantage on your next attack or saving throw',
        'enemy': 'Disadvantage on target attack or saving throw',
        'ally': 'Next hit against nearby ally redirects to you',
        'force_points': f'+{FORCE_POINTS_SPEND_GAIN} Force Points channeled',
    }
    return {
        'ok': True,
        'mode': m,
        'final_free': in_final,
        'point_consumed': point_consumed,
        'window_until': st['window_until'],
        'force_points_gain': fp_gain,
        'state': st,
        'message': f"Call on Destiny ({mode_labels[m]}){' [Final Destiny: point retained]' if in_final else ''}.",
    }


def engine_op_args(prec: dict, player_ref: str | int) -> tuple[str, int, int, int] | None:
    """Format `(who, point, enemy_point, final)` for Phase 2 `coopsandbox destiny`; `None` if unchosen."""
    st = _destiny_dict(prec)
    if not st or not st.get('id'):
        return None
    return (
        str(player_ref),
        1 if st.get('point') else 0,
        1 if st.get('enemy_point') else 0,
        1 if (st.get('final') and not st.get('fulfilled')) else 0,
    )


def _player_tref(pname: str, guest_entry: dict | None = None) -> str:
    cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
    if isinstance(cid, int) and not isinstance(cid, bool) and cid > 0:
        return str(int(cid))
    return str(pname)


_EDUCATION_DEFAULT_SKILLS: tuple[str, ...] = (
    'persuade',
    'computer_use',
    'repair',
    'security',
    'awareness',
    'treat_injury',
    'demolitions',
    'stealth',
)


def apply_fulfillment_reward_to_engine(daemon, pname: str, guest_entry: dict | None = None) -> dict:
    """Sync fulfilled Destiny permanent reward into C++ engine (`engine_reward_applied` guards additive boosts)."""
    if daemon is None or not pname or not hasattr(daemon, '_sandbox_op'):
        return {'ok': True, 'skipped': True, 'reason': 'daemon_unavailable'}
    prec = daemon._ensure_player(pname)
    st = ensure_destiny_fields(prec)
    if not st.get('id') or not st.get('fulfilled'):
        return {'ok': True, 'skipped': True, 'reason': 'not_fulfilled'}
    spec = resolve_destiny(st['id'])
    if spec is None:
        return {'ok': False, 'reason': 'unknown_destiny'}

    tref = _player_tref(pname, guest_entry)
    try:
        if spec.reward_kind in ('ability', 'ability_pair'):
            if st.get('engine_reward_applied'):
                return {'ok': True, 'already_applied': True, 'reward_kind': spec.reward_kind}
            for stat_key, delta in spec.reward_stats:
                daemon._sandbox_op('destiny', tref, 'reward', str(stat_key), int(delta))
            st['engine_reward_applied'] = True
            if hasattr(daemon, '_dirty_players'):
                daemon._dirty_players.add(pname)
            if hasattr(daemon, '_save_players'):
                daemon._save_players(names=[pname])
            return {'ok': True, 'applied_now': True, 'reward_kind': spec.reward_kind}

        if spec.reward_kind == 'skill_proficiency':
            choice = str(st.get('reward_choice') or '').strip().lower()
            if not choice:
                try:
                    from . import origins as origins_mod
                    bg_id = str(prec.get('background') or '').strip()
                    origin_sks = set(
                        origins_mod.effective_skills(bg_id, skill_pick=prec.get('background_skill_pick', ''))
                    ) if bg_id else set()
                except Exception:
                    origin_sks = set()
                choice = next((s for s in _EDUCATION_DEFAULT_SKILLS if s not in origin_sks), 'persuade')
                st['reward_choice'] = choice
            res = daemon._sandbox_op('destiny', tref, 'reward', 'skill', choice)
            was_applied = bool(st.get('engine_reward_applied'))
            if not was_applied:
                st['engine_reward_applied'] = True
                if hasattr(daemon, '_dirty_players'):
                    daemon._dirty_players.add(pname)
                if hasattr(daemon, '_save_players'):
                    daemon._save_players(names=[pname])
            return {'ok': True, 'applied_now': not was_applied, 'reward_kind': spec.reward_kind, 'skill': choice, 'engine': res}

        if spec.reward_kind == 'all_saves':
            val = int(spec.reward_stats[0][1]) if spec.reward_stats else 1
            res = daemon._sandbox_op('destiny', tref, 'reward', 'all_saves', val)
            was_applied = bool(st.get('engine_reward_applied'))
            if not was_applied:
                st['engine_reward_applied'] = True
                if hasattr(daemon, '_dirty_players'):
                    daemon._dirty_players.add(pname)
                if hasattr(daemon, '_save_players'):
                    daemon._save_players(names=[pname])
            return {'ok': True, 'applied_now': not was_applied, 'reward_kind': spec.reward_kind, 'engine': res}
    except RuntimeError as err:
        return {'ok': False, 'error': str(err)}
    return {'ok': True, 'skipped': True, 'reason': 'no_engine_reward'}


def sync_destiny_to_engine(daemon, pname: str, guest_entry: dict | None = None) -> dict:
    """Push player's active Destiny flags (and fulfilled reward) via `coopsandbox destiny`."""
    if daemon is None or not pname or not hasattr(daemon, '_sandbox_op'):
        return {'ok': True, 'skipped': True, 'reason': 'daemon_unavailable'}
    prec = daemon._ensure_player(pname)
    cur_st = _destiny_dict(prec)
    if not cur_st or not cur_st.get('id'):
        return {'ok': True, 'skipped': True, 'reason': 'no_destiny'}
    tref = _player_tref(pname, guest_entry)
    args = engine_op_args(prec, tref)
    if args is None:
        return {'ok': True, 'skipped': True, 'reason': 'no_destiny'}
    try:
        res = dict(daemon._sandbox_op('destiny', *args) or {'ok': True})
    except RuntimeError as err:
        return {'ok': False, 'error': str(err)}
    if cur_st.get('fulfilled'):
        res['reward_sync'] = apply_fulfillment_reward_to_engine(daemon, pname, guest_entry)
    return res


def format_destiny_tag(prec: dict) -> str:
    """Concise read-only label for `!story` chronicle and Comlink menus; `''` if unchosen."""
    if not isinstance(prec, dict):
        return ''
    st = prec.get('destiny')
    if not isinstance(st, dict) or not st.get('id'):
        return ''
    if st.get('secret') and not st.get('revealed'):
        if st.get('final') and not st.get('fulfilled'):
            return 'Secret Destiny (Final)'
        if st.get('point'):
            return 'Secret Destiny (Ready)'
        if st.get('enemy_point'):
            return 'Secret Destiny (Enemy Edge)'
        return 'Secret Destiny'
    spec = resolve_destiny(st['id'])
    name = spec.name if spec else str(st['id'])
    if st.get('fulfilled'):
        status = 'Fulfilled'
    elif st.get('final'):
        status = 'Final'
    elif st.get('point'):
        status = 'Point Ready'
    elif st.get('enemy_point'):
        status = 'Enemy Point'
    else:
        status = 'Seeking'
    return f'{name} ({status})'
