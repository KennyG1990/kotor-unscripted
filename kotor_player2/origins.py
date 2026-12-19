"""SW5e Character Backgrounds for Persistent Galaxy Origin Selection (`ORIGIN-1` / `#200`).

Applies starting skill-proficiency selections, a minor (`+25`, quarter of Rank 1)
faction reputation adjustment via `factions.apply_reputation_delta` (with
automatic 50% rival deduction), and one `DEFAULT_TRAITS` seed in `story_director`.
Inspired by SW5e Backgrounds (sw5e.com).
"""
from dataclasses import dataclass
import math

from . import factions as factions_mod


def _safe_int(val, default: int = 0, *, minimum: int | None = None) -> int:
    """Coerce numeric value to finite int, rejecting bool, None, NaN, and Inf."""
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
    return out

BACKGROUND_FACTION_DELTA = 25
BACKGROUND_TRAIT_DELTA = 1

KOTOR_SKILLS = (
    'computeruse',
    'demolitions',
    'stealth',
    'awareness',
    'persuade',
    'repair',
    'security',
    'treatinjury',
)

SKILL_LABELS = {
    'computeruse': 'Computer Use',
    'demolitions': 'Demolitions',
    'stealth': 'Stealth',
    'awareness': 'Awareness',
    'persuade': 'Persuade',
    'repair': 'Repair',
    'security': 'Security',
    'treatinjury': 'Treat Injury',
}

_SKILL_ALIASES = {
    'computer use': 'computeruse',
    'computeruse': 'computeruse',
    'computer': 'computeruse',
    'technology': 'computeruse',
    'demolitions': 'demolitions',
    'demo': 'demolitions',
    'stealth': 'stealth',
    'awareness': 'awareness',
    'perception': 'awareness',
    'persuade': 'persuade',
    'persuasion': 'persuade',
    'deception': 'persuade',
    'intimidation': 'persuade',
    'repair': 'repair',
    'security': 'security',
    'treat injury': 'treatinjury',
    'treatinjury': 'treatinjury',
    'medicine': 'treatinjury',
}

_DEFAULT_FREE_SKILL_ORDER = (
    'awareness',
    'computeruse',
    'treatinjury',
    'stealth',
    'persuade',
    'repair',
    'security',
    'demolitions',
)

INSURGENT_POOL = ('persuade', 'stealth', 'computeruse')


@dataclass(frozen=True)
class BackgroundSpec:
    background_id: str
    name: str
    feature: str
    skills: tuple[str, ...]
    needs_free_pick: bool
    faction_id: str
    trait: str
    summary: str


BACKGROUNDS: tuple[BackgroundSpec, ...] = (
    BackgroundSpec(
        background_id='soldier',
        name='Soldier',
        feature='Military Rank',
        skills=('persuade',),
        needs_free_pick=True,
        faction_id='republic_fleet',
        trait='honorable',
        summary='Veteran of organized fleet campaigns with Republic Navy contacts.',
    ),
    BackgroundSpec(
        background_id='mandalorian',
        name='Mandalorian',
        feature='Child of Mandalore',
        skills=('persuade',),
        needs_free_pick=True,
        faction_id='mandalorians',
        trait='hunter',
        summary='Raised in the clan warrior code with respect among Mandalorian rallying camps.',
    ),
    BackgroundSpec(
        background_id='bounty_hunter',
        name='Bounty Hunter',
        feature='Ear to the Ground',
        skills=('stealth', 'persuade'),
        needs_free_pick=False,
        faction_id='hunters_lodge',
        trait='hunter',
        summary='Tracked marks across Outer Rim cantinas and knows the Guild bounty boards.',
    ),
    BackgroundSpec(
        background_id='criminal',
        name='Criminal',
        feature='Criminal Contact',
        skills=('stealth', 'persuade'),
        needs_free_pick=False,
        faction_id='black_vulkars',
        trait='corrupt',
        summary='Cut teeth in swoop-gang rackets with an informant line into underworld cells.',
    ),
    BackgroundSpec(
        background_id='urchin',
        name='Urchin',
        feature='City of Secrets',
        skills=('stealth', 'persuade'),
        needs_free_pick=False,
        faction_id='hidden_beks',
        trait='ruthless',
        summary='Survived Lower City back-alleys and knows how street crews move unseen.',
    ),
    BackgroundSpec(
        background_id='smuggler',
        name='Smuggler',
        feature='Careful Selection',
        skills=('stealth', 'persuade'),
        needs_free_pick=False,
        faction_id='the_exchange',
        trait='corrupt',
        summary='Ran spice and salvage past customs patrols through Exchange shadow routes.',
    ),
    BackgroundSpec(
        background_id='noble',
        name='Noble',
        feature='Position of Privilege',
        skills=('persuade',),
        needs_free_pick=True,
        faction_id='',
        trait='diplomat',
        summary='Born to high-born courts where title opens doors without extra starting credits.',
    ),
    BackgroundSpec(
        background_id='scientist',
        name='Scientist',
        feature='Scientific Method',
        skills=('treatinjury', 'computeruse'),
        needs_free_pick=False,
        faction_id='czerka_corp',
        trait='scholar',
        summary='Field researcher versed in kolto biochemistry and Czerka lab terminals.',
    ),
    BackgroundSpec(
        background_id='spacer',
        name='Spacer',
        feature='Well-Traveled',
        skills=('computeruse',),
        needs_free_pick=True,
        faction_id='',
        trait='diplomat',
        summary='Spent a lifetime along hyperlanes knowing docking protocols and nav consoles.',
    ),
    BackgroundSpec(
        background_id='insurgent',
        name='Insurgent',
        feature='Rebel Kinship',
        skills=('persuade', 'stealth'),
        needs_free_pick=False,
        faction_id='wookiee_resistance',
        trait='defector',
        summary='Sabotaged occupiers alongside Shadowlands cells before hitting the open stars.',
    ),
    BackgroundSpec(
        background_id='force_adept',
        name='Force Adept',
        feature='Guided by the Force',
        skills=('awareness', 'persuade'),
        needs_free_pick=False,
        faction_id='',
        trait='merciful',
        summary='Felt quiet intuitions outside any academy (flavour only; no Force powers granted).',
    ),
    BackgroundSpec(
        background_id='jedi',
        name='Jedi',
        feature='Shelter of the Faithful',
        skills=('persuade',),
        needs_free_pick=True,
        faction_id='jedi_order',
        trait='merciful',
        summary='Served near Enclave archivists and temples (flavour only; trials still unlock the Force).',
    ),
    BackgroundSpec(
        background_id='sith',
        name='Sith',
        feature='Feared',
        skills=('persuade',),
        needs_free_pick=True,
        faction_id='sith_academy',
        trait='ruthless',
        summary='Moved in the shadow of Sith acolytes (flavour only; trials still unlock the Force).',
    ),
)

BACKGROUND_BY_ID = {spec.background_id: spec for spec in BACKGROUNDS}

_BACKGROUND_ALIASES = {
    'bounty hunter': 'bounty_hunter',
    'bountyhunter': 'bounty_hunter',
    'force adept': 'force_adept',
    'forceadept': 'force_adept',
    'republic soldier': 'soldier',
}


def ensure_origin_fields(prec: dict) -> dict:
    """Populate `ORIGIN-1` background fields on new or migrated player records."""
    if not isinstance(prec, dict):
        return {}
    prec.setdefault('background', '')
    prec.setdefault('background_skill_pick', '')
    prec.setdefault('background_offered', False)
    prec.setdefault('background_seeded', False)
    return prec


def resolve_background(raw) -> BackgroundSpec | None:
    """Resolve user/menu input to a `BackgroundSpec` or `None`."""
    txt = ' '.join(str(raw or '').strip().lower().split())
    if not txt:
        return None
    if txt in BACKGROUND_BY_ID:
        return BACKGROUND_BY_ID[txt]
    under = txt.replace('-', '_').replace(' ', '_')
    if under in BACKGROUND_BY_ID:
        return BACKGROUND_BY_ID[under]
    if txt in _BACKGROUND_ALIASES:
        return BACKGROUND_BY_ID[_BACKGROUND_ALIASES[txt]]
    for spec in BACKGROUNDS:
        if txt == spec.name.lower():
            return spec
    return None


def normalize_skill(raw) -> str:
    """Normalize a KotOR/SW5e skill name to a canonical KotOR skill key or `''`."""
    txt = ' '.join(str(raw or '').strip().lower().replace('_', ' ').replace('-', ' ').split())
    return _SKILL_ALIASES.get(txt, '')


def effective_skills(background_id: str, skill_pick: str = '', species_skills=()) -> tuple[str, ...]:
    """Return 2 non-stacking KotOR skills for `background_id`, deduplicated against `species_skills`."""
    spec = resolve_background(background_id)
    if spec is None:
        return ()
    sp_set = {k for k in (normalize_skill(s) for s in (species_skills or ())) if k}
    pick = normalize_skill(skill_pick)
    base_skills = list(spec.skills)
    if spec.background_id == 'insurgent' and pick in INSURGENT_POOL and pick not in base_skills:
        base_skills = [base_skills[0], pick]
    chosen: list[str] = []
    for sk in base_skills:
        if sk not in sp_set and sk not in chosen:
            chosen.append(sk)
    if pick and pick not in sp_set and pick not in chosen and len(chosen) < 2:
        chosen.append(pick)
    for sk in _DEFAULT_FREE_SKILL_ORDER:
        if len(chosen) >= 2:
            break
        if sk not in sp_set and sk not in chosen:
            chosen.append(sk)
    return tuple(chosen[:2])


def apply_background(prec: dict, background_id: str, *, skill_pick: str = '', allow_change: bool = False) -> dict:
    """Apply `background_id` to `prec` once (standing +25, chronicle trait +1, zero Force powers/credits)."""
    if not isinstance(prec, dict):
        return dict(ok=False, background='', feature='', skills=(), faction_result=None, trait_applied='', seeded_now=False, message='Invalid player record.')
    ensure_origin_fields(prec)
    spec = resolve_background(background_id)
    if spec is None:
        return dict(
            ok=False,
            background=prec.get('background', ''),
            feature='',
            skills=(),
            faction_result=None,
            trait_applied='',
            seeded_now=False,
            message=f'Unknown background {background_id!r}.',
        )
    if prec.get('background') and not allow_change:
        return dict(
            ok=False,
            background=prec['background'],
            feature='',
            skills=(),
            faction_result=None,
            trait_applied='',
            seeded_now=False,
            message=f"Background already set to {prec['background']}.",
        )

    skills = effective_skills(spec.background_id, skill_pick=skill_pick)
    pick_clean = normalize_skill(skill_pick)
    if not pick_clean and len(skills) >= 2 and (spec.needs_free_pick or skills[1] not in spec.skills):
        pick_clean = skills[1]

    prec['background'] = spec.background_id
    prec['background_offered'] = True
    prec['background_skill_pick'] = pick_clean

    faction_result = None
    trait_applied = ''
    seeded_now = False
    if not prec.get('background_seeded'):
        if spec.faction_id:
            faction_result = factions_mod.apply_reputation_delta(prec, spec.faction_id, BACKGROUND_FACTION_DELTA)
        from . import story_director as story_mod
        ch = story_mod.ensure_chronicle(prec)
        traits = ch.setdefault('traits', dict(story_mod.DEFAULT_TRAITS))
        traits[spec.trait] = _safe_int(traits.get(spec.trait), 0, minimum=0) + BACKGROUND_TRAIT_DELTA
        trait_applied = spec.trait
        prec['background_seeded'] = True
        seeded_now = True

    skill_txt = ' + '.join(SKILL_LABELS.get(s, s) for s in skills)
    return dict(
        ok=True,
        background=spec.background_id,
        feature=spec.feature,
        skills=skills,
        faction_result=faction_result,
        trait_applied=trait_applied,
        seeded_now=seeded_now,
        message=f'Background set: {spec.name} ({spec.feature}) - Skills: {skill_txt}.',
    )


def allow_background_respec(prec: dict) -> None:
    """Permit re-picking character background after `!respec confirm` without re-seeding faction standing."""
    if not isinstance(prec, dict):
        return
    ensure_origin_fields(prec)
    prec['background'] = ''
    prec['background_skill_pick'] = ''
    prec['background_offered'] = False


def format_background_tag(prec: dict) -> str:
    """Short background label for `!story`, e.g. `'Soldier (Military Rank)'`, or `''`."""
    if not isinstance(prec, dict):
        return ''
    spec = resolve_background(prec.get('background'))
    if spec is None:
        return ''
    return f'{spec.name} ({spec.feature})'


def sync_origin_to_engine(daemon, pname: str, guest_entry: dict | None = None, *, species_skills=()) -> dict:
    """Push active origin background & proficiency skills (or `clear`) via `coopsandbox set_origin`."""
    if daemon is None or not pname or not hasattr(daemon, '_sandbox_op'):
        return {'ok': False, 'error': 'daemon_unavailable'}
    prec = daemon._ensure_player(pname)
    ensure_origin_fields(prec)
    cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
    tref = str(int(cid)) if isinstance(cid, int) and not isinstance(cid, bool) and cid > 0 else str(pname)
    bg_id = str(prec.get('background') or '').strip()
    try:
        if bg_id:
            skills = effective_skills(
                bg_id,
                skill_pick=prec.get('background_skill_pick', ''),
                species_skills=species_skills,
            )
            if not skills:
                return {'ok': False, 'error': f'unknown_background:{bg_id}'}
            res = daemon._sandbox_op('set_origin', tref, bg_id, ','.join(skills))
        else:
            res = daemon._sandbox_op('set_origin', tref, 'clear')
        return dict(res or {'ok': True})
    except RuntimeError as err:
        return {'ok': False, 'error': str(err)}
