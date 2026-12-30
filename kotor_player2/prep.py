"""Preparing before trouble and mending wounds between fights (Wave 1, F1).

Out of combat, a companion may use a carried stimulant, shield or medpac (use_item) or call on a non-hostile Force
power they actually have (use_power), by itself or in a "then" chain before opening a door or walking into danger.
In a fight, their combat habits and the game's own companion brain handle rounds without mid-fight model calls.

When "heals" is on and no fight is going on, a companion who knows Cure or Heal and has Force points left mends a
wounded partner or themselves (at or below three-quarters health) before spending finite medpacs.
"""
from .heal import BODIES, state_of
from .persona import looks

PREP_USES = ('guard', 'heal')
HEAL_POWERS = ('heal', 'cure')
FORCE_HEAL_HURT = 0.75      # decided 2026-11-23: out of combat, Force heal at <= 75% before spending medpacs
FORCE_HEAL_MIN_FP = 5       # enough Force points for a basic Cure without spamming an empty pool
FORCE_HEAL_AGAIN = 10       # seconds before automatic Force recovery tries again
STEP_SECONDS = 2.2          # seconds a prep item or power step runs before the next step in "then" clears the queue

RULE = (
    '- Out of a fight ("fighting" is false), you can prepare before trouble or see to wounds with what you carry or know:\n'
    '  * use_item uses a carried stimulant, shield or medpac from WHAT YOU CARRY ("skill" is its id after "id", '
    'never a thrown grenade). target_id: null uses it on YOURSELF only; to mend your partner with a medpac, you MUST '
    'set target_id to your partner\'s numeric "id" under "leader" (or another\'s under "travellers"). Stimulants and '
    'shields only work on yourself (target_id: null).\n'
    '  * use_power calls on a non-hostile Force power listed under FORCE POWERS YOU HAVE ("skill" is its name, '
    'such as Cure, Heal, Force Aura or Force Valor; never an attack power). target_id: null casts on YOURSELF; '
    'to mend or steady your partner, set target_id to their numeric "id" under "leader" (prefer Cure or Heal before '
    'spending a medpac when you have Force powers that heal).\n'
    '  Both may stand in "then" before opening a door or going in (for instance use_item or use_power first, then '
    'interact on the door). Never use either while "fighting" is true: in a fight your combat habits act on their own.\n'
)


def prep_items(gear):
    """Carried items in their bag that steady/shield ('guard') or mend ('heal'). Never thrown grenades ('attack')."""
    return [item for item in (gear or {}).get('bag') or []
            if isinstance(item, dict) and item.get('use') in PREP_USES and item.get('tpl')]


def resolve_prep_item(gear, which):
    """The carried prep/healing item matching `which` (by template id or localized name), or ValueError in world words."""
    wanted = ' '.join(str(which or '').split()).strip().lower()
    if not wanted:
        raise ValueError('say which item you mean to use')
    bag = [item for item in (gear or {}).get('bag') or [] if isinstance(item, dict) and item.get('tpl')]
    match = next((i for i in bag if str(i.get('tpl') or '').lower() == wanted), None)
    if match is None:
        match = next((i for i in bag if ' '.join(str(i.get('name') or '').split()).lower() == wanted), None)
    if match is None:
        raise ValueError('you are not carrying that')
    if match.get('use') == 'attack':
        raise ValueError('that is thrown at an enemy in a fight, not used to prepare or mend')
    if match.get('use') not in PREP_USES:
        raise ValueError('that is worn or held, not used like a medpac or a stimulant')
    return match


def _is_hostile_power(power, fight_facts=None):
    if power.get('hostile') is True:
        return True
    pid = power.get('id')
    pname = ' '.join(str(power.get('name') or '').split()).lower()
    for entry in (fight_facts or {}).get('powers') or ():
        if not isinstance(entry, dict):
            continue
        if (pid is not None and entry.get('id') == pid) or (
                pname and ' '.join(str(entry.get('name') or '').split()).lower() == pname):
            return bool(entry.get('hostile'))
    return False


def resolve_prep_power(own_sheet, which, fight_facts=None):
    """dict(id, name, healing) for a known non-hostile Force power on `own_sheet`, or ValueError in world words."""
    wanted = ' '.join(str(which or '').split()).strip()
    if not wanted:
        raise ValueError('name the Force power you mean to use')
    powers = [p for p in (own_sheet or {}).get('powers') or []
              if isinstance(p, dict) and type(p.get('id')) is int and p.get('name')]
    if not powers:
        raise ValueError('you have no trained Force powers')
    match = None
    if wanted.isdigit():
        pid = int(wanted)
        match = next((p for p in powers if p['id'] == pid), None)
    if match is None:
        low = wanted.lower()
        match = next((p for p in powers if ' '.join(str(p['name']).split()).lower() == low), None)
    if match is None:
        raise ValueError('you do not have that Force power')
    if _is_hostile_power(match, fight_facts):
        raise ValueError('that power is for striking an enemy, not for preparing or mending')
    force = (own_sheet or {}).get('force')
    max_force = (own_sheet or {}).get('maxForce')
    if isinstance(force, (int, float)) and not isinstance(force, bool) and (max_force or 0) > 0 and force <= 0:
        raise ValueError('you have no strength in the Force left just now')
    clean_name = ' '.join(str(match['name']).split())
    return dict(id=int(match['id']), name=clean_name, healing=clean_name.lower() in HEAL_POWERS)


def allowed_prep_target(target_id, context, *, for_guard=False, ids_seen=None):
    """(resolved_host_id or None for self, target_name or None for self). Refuses enemies, strangers, and guard-on-other."""
    context = context or {}
    own = context.get('own') or {}
    if target_id is None or (own.get('id') is not None and target_id == own.get('id')):
        return None, None
    if for_guard:
        raise ValueError('that only works on yourself')
    leader = context.get('leader') or {}
    if leader.get('id') is not None and target_id == leader.get('id'):
        seen = state_of(leader)
        if leader.get('dead') or (seen is not None and seen[1] <= 0):
            raise ValueError('they have already fallen')
        return int(target_id), leader.get('name') or 'your partner'
    travellers = context.get('travellers') or {}
    named = next((n for n, i in travellers.items() if i == target_id), None)
    party_set = set(context.get('party_with_you') or ()) | set(travellers)
    if named is None:
        for obj in context.get('nearby') or ():
            if obj.get('id') == target_id and obj.get('name') in party_set:
                if obj.get('dead'):
                    raise ValueError('they have already fallen')
                return int(target_id), obj['name']
    if named is None and isinstance(ids_seen, dict):
        seen_name = (ids_seen.get(target_id) or (None, 0))[0]
        if seen_name in party_set:
            named = seen_name
    if named:
        current = travellers.get(named, target_id)
        near = next((x for x in context.get('nearby') or () if x.get('id') == current or x.get('name') == named), None)
        if near and near.get('dead'):
            raise ValueError('they have already fallen')
        return int(current), named
    raise ValueError('they are not someone travelling with you')


def force_recovery(context, own_sheet, fight_facts=None):
    """Out-of-combat Force healing reflex: returns (power_dict, whom_dict) when someone is at <= 75% HP and the
    companion knows Heal or Cure with enough Force points, else None."""
    context = context or {}
    if context.get('fighting') or not context.get('connected') or not context.get('actions_allowed'):
        return None
    force = (own_sheet or {}).get('force')
    if not isinstance(force, (int, float)) or isinstance(force, bool) or force < FORCE_HEAL_MIN_FP:
        return None
    chosen_power = None
    for name in HEAL_POWERS:
        try:
            chosen_power = resolve_prep_power(own_sheet, name, fight_facts)
            break
        except ValueError:
            continue
    if chosen_power is None:
        return None
    worst = None
    for key, is_own in BODIES:
        body = context.get(key) or {}
        seen = state_of(body)
        if not seen or seen[1] <= 0 or seen[0] > FORCE_HEAL_HURT or body.get('id') is None:
            continue
        if worst is None or seen[0] < worst[0]:
            worst = (seen[0], dict(own=is_own, id=body['id'],
                                   name=body.get('name') or ('them' if not is_own else 'you'),
                                   hp=seen[1], full=seen[2]))
    return (chosen_power, worst[1]) if worst else None


def record_use(actor_name, thing, target_name=None, *, body=None):
    """Plain record sentence for what was used and on whom."""
    seen = state_of(body) if isinstance(body, dict) else None
    state = looks(seen[1], seen[2]) if seen and seen[0] < 1.0 else ''
    if not target_name:
        return f"{actor_name} used {thing}" + (f" on themselves when they were {state}." if state else '.')
    return f"{actor_name} used {thing} on {target_name}" + (f", who was {state}." if state else '.')


def cause_use(thing, body=None):
    """Debt cause when they mend their partner."""
    seen = state_of(body) if isinstance(body, dict) else None
    state = looks(seen[1], seen[2]) if seen and seen[0] < 1.0 else 'hurt'
    return f"You used {thing} on them when they were {state}."
