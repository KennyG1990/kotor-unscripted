"""Per-Character Emergent Story Director & Grounded LLM NPC Sync (`kotor_player2/story_director.py`).

Implements `STORY-1`, synthesizing four verified industry narrative architectures:
  1. Storylets / Quality-Based Narratives (QBN): quests unlock dynamically from live character
     qualities (Act, alignment band, class group, affiliations, traits, origin, Nemeses) instead of
     hardcoded linear chapter scripts.
  2. Wildermyth Personal Arcs + Trivial Pacing: weaves meaningful character-defining arcs with
     grounded local errands so galaxies feel alive without constant melodrama.
  3. Skyrim Radiant Dynamic Casting: casts `{player}`, `{planet}`, `{origin}`, `{faction}`,
     `{rival_faction}`, and `{nemesis}` into validated `QUEST-1`/`QUEST-2` stage graphs.
  4. Shadow of Mordor Nemesis System + PDVA (Plan-Diff-Validate-Apply): defections, bribes, and
     rival clashes forge persistent Nemeses; Player2/OpenRouter NPC dialogue outputs structured
     intent JSON that MUST pass deterministic server validation (`inventory`, `HQ`, `stage_index`)
     before mutating any engine state.
"""
from dataclasses import dataclass
import math
import random
import re
import time
import uuid

from . import (
    ailive_cards as cards_mod,
    ailive_compiler as compiler_mod,
    ailive_decisions as dec_mod,
    ailive_gossip as gossip_mod,
    area_card as area_mod,
    destiny as destiny_mod,
    dynamic_quests as dq_mod,
    factions as factions_mod,
    sandbox as sandbox_mod,
)

ACT_TITLES = {
    1: 'Act I: Frontier Spark',
    2: 'Act II: Crucible of Loyalties',
    3: 'Act III: Shadow & Reckoning',
    4: 'Act IV: Echoes of the Old Republic',
}

DEFAULT_TRAITS = {
    'honorable': 0,
    'ruthless': 0,
    'merciful': 0,
    'corrupt': 0,
    'diplomat': 0,
    'hunter': 0,
    'scholar': 0,
    'defector': 0,
}

_NEMESIS_FIRST = ('Krel', 'Vasha', 'Toren', 'Daxor', 'Nyla', 'Skir', 'Valik', 'Jora')
_NEMESIS_EPITHET = {
    'defection': 'the Oath-Scorned',
    'corrupt': 'the Unbought Witness',
    'false_verdict': 'the Wronged Avenging Blade',
    'rivalry': 'the Rival Enforcer',
    'mercy': 'the Unsettled Score',
}


@dataclass(frozen=True)
class StoryletSpec:
    storylet_id: str
    tier: str                  # 'personal_arc' | 'meaningful' | 'trivial'
    archetype: str             # must exist in dq_mod.QUEST_ARCHETYPES
    min_act: int
    max_act: int
    alignment_band: str = 'any'          # 'any' | 'light' | 'gray' | 'dark'
    requires_nemesis: bool = False
    requires_affiliation: bool = False
    requires_class_group: str = 'any'    # 'any' | 'force' | 'martial' | 'scoundrel' | 'tech'
    requires_trait: str = ''
    title_tpl: str = ''
    briefing_tpl: str = ''
    npc_hook_tpl: str = ''


STORYLETS: tuple[StoryletSpec, ...] = (
    StoryletSpec(
        storylet_id='act1_origin_heirloom',
        tier='trivial',
        archetype='stolen_heirloom_recovery',
        min_act=1, max_act=2,
        title_tpl='Echoes of {origin}: Stolen Token',
        briefing_tpl='A local thief lifted a keepsake tied to your {origin} past near {planet}. Track them down and recover it.',
        npc_hook_tpl='Every spacer carries a piece of where they began, {player}.',
    ),
    StoryletSpec(
        storylet_id='act1_quiet_droid_errand',
        tier='trivial',
        archetype='droid_repair_fetch',
        min_act=1, max_act=4,
        title_tpl="The Quiet Mechanic's Debt on {planet}",
        briefing_tpl='A service droid froze near the {planet} docks. Diagnose it, fetch the spare regulator, and restore it.',
        npc_hook_tpl='Not every turning point in the galaxy requires a blaster, {player}.',
    ),
    StoryletSpec(
        storylet_id='act1_smuggler_errand',
        tier='trivial',
        archetype='smuggler_courier_run',
        min_act=1, max_act=4,
        title_tpl='Sealed Courier Parcel ({planet})',
        briefing_tpl='Collect the dead-drop parcel before customs sweeps {planet} and deliver it intact.',
        npc_hook_tpl='Keep your head down and your pouch closed, {player}.',
    ),
    StoryletSpec(
        storylet_id='act1_cantina_murder',
        tier='meaningful',
        archetype='murder_investigation',
        min_act=1, max_act=3,
        title_tpl='Shadow Over {planet}: Dockside Slaying',
        briefing_tpl='A witness with ties to {faction} died under suspicious fire on {planet}. Uncover the real killer.',
        npc_hook_tpl='Blood spilled near neutral docks always leaves a trail.',
    ),
    StoryletSpec(
        storylet_id='act2_light_guardian_rescue',
        tier='personal_arc',
        archetype='hostage_rescue',
        min_act=2, max_act=4,
        alignment_band='light',
        title_tpl='Mercy Trial: Captive on {planet}',
        briefing_tpl='Your merciful reputation reached desperate ears on {planet}. Clear the captors and free the hostage.',
        npc_hook_tpl='Those you spared once whispered your name when trouble struck again.',
    ),
    StoryletSpec(
        storylet_id='act2_dark_ruthless_hunt',
        tier='personal_arc',
        archetype='bounty_execution',
        min_act=2, max_act=4,
        alignment_band='dark',
        title_tpl='Iron Price: Silence Rival of {faction}',
        briefing_tpl='A marked dissident defies {faction} in {planet}. Hunt them down and bring back iron proof.',
        npc_hook_tpl='Fear travels faster than hyperdrive, {player}. Collect your due.',
    ),
    StoryletSpec(
        storylet_id='act2_gray_diplomacy_nexus',
        tier='personal_arc',
        archetype='faction_diplomacy_mediation',
        min_act=2, max_act=4,
        title_tpl='Price of Loyalty: {faction} vs {rival_faction}',
        briefing_tpl='Two envoys on {planet} stand inches from gunfire. Arbitrate their charter—or exploit the split.',
        npc_hook_tpl='On contested worlds, a signed word hits harder than thermal ordnance.',
    ),
    StoryletSpec(
        storylet_id='act2_nemesis_ambush_contract',
        tier='personal_arc',
        archetype='bounty_execution',
        min_act=2, max_act=4,
        requires_nemesis=True,
        title_tpl='Shadow From Your Past: {nemesis}',
        briefing_tpl='{nemesis} has not forgotten: "{grudge}". Intercept their strike cell in {planet} before they ambush you.',
        npc_hook_tpl='Old grudges always catch up at the spaceport, {player}.',
    ),
    StoryletSpec(
        storylet_id='act2_affiliation_sabotage',
        tier='meaningful',
        archetype='sabotage_sweep',
        min_act=2, max_act=4,
        requires_affiliation=True,
        title_tpl='{faction} Counter-Sweep on {planet}',
        briefing_tpl='{rival_faction} scouts tapped relays around {planet}. Slice their receivers cleanly for {faction}.',
        npc_hook_tpl='{faction} expects initiative from sworn ranks.',
    ),
    StoryletSpec(
        storylet_id='act2_tech_relay_salvage',
        tier='meaningful',
        archetype='salvage_recovery',
        min_act=1, max_act=4,
        requires_class_group='tech',
        title_tpl='Encrypted Salvage Sweep ({planet})',
        briefing_tpl='A downed probe near {planet} still holds intact telemetry. Crack its sentry and secure the core.',
        npc_hook_tpl='Your technical eye can read circuits others only scorch.',
    ),
    StoryletSpec(
        storylet_id='act3_force_convergence_rift',
        tier='personal_arc',
        archetype='dark_nexus_purification',
        min_act=2, max_act=4,
        requires_class_group='force',
        title_tpl='The Fractured Convergence ({planet})',
        briefing_tpl='A Force scar pulses beneath {planet}. Defeat its guardian, then cleanse its echo or siphon its fury.',
        npc_hook_tpl='The Force tests every conviction twice: once in combat, once in choice.',
    ),
    StoryletSpec(
        storylet_id='act3_nemesis_vip_vendetta',
        tier='personal_arc',
        archetype='vip_escort_extraction',
        min_act=3, max_act=4,
        requires_nemesis=True,
        title_tpl="{nemesis}'s Vendetta: Extract the Witness",
        briefing_tpl='{nemesis} sent hunters to silence an ally on {planet} over your past deeds ({grudge}). Escort them clear.',
        npc_hook_tpl='Someone is turning your own history into bait, {player}.',
    ),
    StoryletSpec(
        storylet_id='act3_corrupt_ledger_reckoning',
        tier='meaningful',
        archetype='murder_investigation',
        min_act=2, max_act=4,
        requires_trait='corrupt',
        title_tpl='Syndicate Blowback on {planet}',
        briefing_tpl='Someone tied to earlier hush-money deals turned up dead on {planet}. Settle the trail before it names you.',
        npc_hook_tpl='Credits buy silence for a cycle, never forever.',
    ),
    StoryletSpec(
        storylet_id='act3_martial_apex_cull',
        tier='meaningful',
        archetype='cull_hunt',
        min_act=1, max_act=4,
        requires_class_group='martial',
        title_tpl='Trial of Iron: Apex Pack on {planet}',
        briefing_tpl='Cut down the surging predator pack outside {planet} and return an Apex Trophy as proof.',
        npc_hook_tpl='True warriors measure standing in surviving prey.',
    ),
    StoryletSpec(
        storylet_id='act4_old_republic_reckoning',
        tier='personal_arc',
        archetype='dark_nexus_purification',
        min_act=4, max_act=4,
        title_tpl='Legacy of the Old Republic ({planet})',
        briefing_tpl='An ancient wound matching your deeds stirs across {planet}. Confront its Sentinel and seal your legacy.',
        npc_hook_tpl='Everything you chose across these stars has led to moments like this.',
    ),
    StoryletSpec(
        storylet_id='act4_nemesis_final_settlement',
        tier='personal_arc',
        archetype='bounty_execution',
        min_act=3, max_act=4,
        requires_nemesis=True,
        title_tpl='Final Settlement With {nemesis}',
        briefing_tpl='{nemesis} challenges you openly in {planet} ({grudge}). End this blood feud once and for all.',
        npc_hook_tpl='One of you walks away from {planet} without looking back.',
    ),
)


def _safe_int(val, default: int = 0, *, minimum: int | None = None, maximum: int | None = None) -> int:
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
    if maximum is not None and out > maximum:
        out = maximum
    return out


def _safe_float(val, default: float = 0.0, *, minimum: float | None = None, maximum: float | None = None) -> float:
    """Coerce numeric value to finite float, rejecting bool, None, NaN, and Inf."""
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


def alignment_band_of(alignment: int) -> str:
    val = _safe_int(alignment, 50)
    if val >= 65:
        return 'light'
    if val <= 35:
        return 'dark'
    return 'gray'


def class_group_of(prec: dict) -> str:
    cls_key = str(prec.get('advanced_class') or prec.get('class_key') or 'soldier').strip().lower()
    if prec.get('awakened') or cls_key in ('guardian', 'consular', 'sentinel', 'weapon_master', 'jedi_master', 'watchman', 'sith_marauder', 'sith_lord', 'sith_assassin'):
        return 'force'
    if cls_key in ('scoundrel', 'gunslinger'):
        return 'scoundrel'
    if cls_key in ('scout', 'tech_specialist'):
        return 'tech'
    return 'martial'


def ensure_chronicle(prec: dict) -> dict:
    """Ensure `prec['chronicle']` exists and self-heal corrupt numeric fields."""
    if not isinstance(prec, dict):
        return {}
    ch = prec.get('chronicle')
    if not isinstance(ch, dict):
        ch = {}
        prec['chronicle'] = ch
    act = _safe_int(ch.get('act'), 1, minimum=1, maximum=4)
    ch['act'] = act
    if not isinstance(ch.get('act_title'), str) or not ch.get('act_title'):
        ch['act_title'] = ACT_TITLES[act]
    traits = ch.get('traits')
    if not isinstance(traits, dict):
        traits = {}
        ch['traits'] = traits
    for k, dv in DEFAULT_TRAITS.items():
        traits.setdefault(k, dv)
    for tk, tv in list(traits.items()):
        traits[tk] = _safe_int(tv, 0, minimum=0)
    if not isinstance(ch.get('deeds'), list):
        ch['deeds'] = []
    else:
        clean_deeds = []
        for d in ch['deeds']:
            if isinstance(d, dict):
                d['ts'] = _safe_float(d.get('ts'), 0.0, minimum=0.0)
                d['alignment_delta'] = _safe_int(d.get('alignment_delta'), 0)
                clean_deeds.append(d)
        ch['deeds'] = clean_deeds
    if not isinstance(ch.get('nemeses'), list):
        ch['nemeses'] = []
    else:
        clean_nems = []
        for n in ch['nemeses']:
            if isinstance(n, dict):
                n['encounters'] = _safe_int(n.get('encounters'), 0, minimum=0)
                n['created_ts'] = _safe_float(n.get('created_ts'), 0.0, minimum=0.0)
                clean_nems.append(n)
        ch['nemeses'] = clean_nems
    if not isinstance(ch.get('npc_memory'), dict):
        ch['npc_memory'] = {}
    if not isinstance(ch.get('recent_storylets'), list):
        ch['recent_storylets'] = []
    if not isinstance(ch.get('recent_archetypes'), list):
        raw_ra = prec.get('recent_archetypes')
        ch['recent_archetypes'] = list(raw_ra if isinstance(raw_ra, (list, tuple)) else ())[-4:]
    ch['pacing_counter'] = _safe_int(ch.get('pacing_counter'), 0, minimum=0)
    prec['recent_archetypes'] = list(ch['recent_archetypes'])[-4:]
    recompute_act(prec)
    return ch


def recompute_act(prec: dict) -> int:
    ch = prec.get('chronicle') if isinstance(prec, dict) else None
    if not isinstance(ch, dict):
        return 1
    deeds = ch.get('deeds') or ()
    meaningful_deeds = sum(
        1 for d in deeds
        if isinstance(d, dict) and d.get('kind') in (
            'faction_inducted', 'faction_defected', 'righteous_conviction', 'bribed',
            'false_verdict', 'light_cleanse', 'dark_siphon', 'spared_thief',
            'executed_thief', 'peace_brokered', 'nemesis_defeated', 'meaningful_quest',
        )
    )
    lvl = _safe_int(prec.get('last_level'), 1, minimum=1)
    rep_map = prec.get('reputation') if isinstance(prec.get('reputation'), dict) else {}
    rep_max = max((_safe_int(v, 0) for v in rep_map.values()), default=0)
    if lvl >= 14 or meaningful_deeds >= 8 or rep_max >= 450:
        act = 4
    elif lvl >= 9 or meaningful_deeds >= 5 or bool(prec.get('awakened')) or rep_max >= 250:
        act = 3
    elif lvl >= 4 or meaningful_deeds >= 2 or bool(prec.get('affiliations')):
        act = 2
    else:
        act = 1
    ch['act'] = act
    ch['act_title'] = ACT_TITLES[act]
    return act


def active_nemeses(prec: dict) -> list[dict]:
    ch = ensure_chronicle(prec)
    return [n for n in ch.get('nemeses', ()) if isinstance(n, dict) and n.get('status') in ('active', 'escaped')]


def maybe_forge_nemesis(prec: dict, *, cause: str, planet: str = 'Taris', faction_id: str = '',
                        grudge: str = '', rng=None) -> dict | None:
    """Create a persistent Nemesis rival tied to a player choice (capped at 3 active)."""
    ch = ensure_chronicle(prec)
    current = active_nemeses(prec)
    if len(current) >= 3:
        return None
    r = rng or random.Random()
    used_names = {n.get('name', '').split(' ')[0] for n in ch.get('nemeses', ())}
    pool = [fn for fn in _NEMESIS_FIRST if fn not in used_names] or list(_NEMESIS_FIRST)
    first = r.choice(pool)
    epithet = _NEMESIS_EPITHET.get(cause, 'the Unsettled Rival')
    fspec = factions_mod.FACTION_BY_ID.get(faction_id)
    title_str = f"{fspec.short_label} Nemesis" if fspec else 'Rim Nemesis'
    nem = dict(
        nemesis_id=uuid.uuid4().hex[:8],
        name=f"{first} {epithet}",
        title=title_str,
        faction_id=str(faction_id or ''),
        tpl_k1=('g_darkjedi01' if faction_id in ('jedi_order', 'sith_academy', 'genoharadan') else 'g_mandalor01'),
        tpl_k2=('g_darkjedi01' if faction_id in ('jedi_order', 'sith_academy', 'genoharadan') else 'g_sithcomm01'),
        grudge=grudge or f"Swore vengeance after '{cause}' on {planet}",
        encounters=0,
        status='active',
        planet=planet or 'Taris',
        created_ts=round(time.time(), 1),
    )
    ch['nemeses'].append(nem)
    return nem


def record_deed(prec: dict, kind: str, *, title: str = '', planet: str = '', faction_id: str = '',
                outcome: str = '', alignment_delta: int = 0, summary: str = '',
                nemesis_id: str = '', rng=None) -> dict:
    """Record a canonical Chronicle deed, update traits/Act, and evolve or settle Nemeses."""
    ch = ensure_chronicle(prec)
    traits = ch['traits']
    low_k = str(kind or outcome or '').lower()
    if low_k in ('righteous_conviction', 'light_cleanse', 'peace_brokered', 'faction_inducted'):
        traits['honorable'] = _safe_int(traits.get('honorable'), 0, minimum=0) + 1
    if low_k in ('spared_thief', 'peace_brokered', 'light_cleanse', 'hostage_rescued'):
        traits['merciful'] = _safe_int(traits.get('merciful'), 0, minimum=0) + 1
    if low_k in ('bribed', 'false_verdict', 'buyoff_thief'):
        traits['corrupt'] = _safe_int(traits.get('corrupt'), 0, minimum=0) + 1
    if low_k in ('executed_thief', 'dark_siphon', 'bounty_execution'):
        traits['ruthless'] = _safe_int(traits.get('ruthless'), 0, minimum=0) + 1
    if low_k in ('peace_brokered', 'persuaded_thief', 'faction_diplomacy_mediation'):
        traits['diplomat'] = _safe_int(traits.get('diplomat'), 0, minimum=0) + 1
    if low_k in ('bounty_execution', 'cull_hunt', 'nemesis_defeated'):
        traits['hunter'] = _safe_int(traits.get('hunter'), 0, minimum=0) + 1
    if low_k in ('dark_nexus_purification', 'murder_investigation', 'droid_repair_fetch'):
        traits['scholar'] = _safe_int(traits.get('scholar'), 0, minimum=0) + 1
    if low_k == 'faction_defected':
        traits['defector'] = _safe_int(traits.get('defector'), 0, minimum=0) + 1

    entry = dict(
        ts=round(time.time(), 1),
        kind=low_k,
        title=str(title or low_k)[:64],
        planet=str(planet or 'Galaxy'),
        faction_id=str(faction_id or ''),
        outcome=str(outcome or low_k),
        alignment_delta=_safe_int(alignment_delta, 0),
        summary=str(summary or title or low_k)[:140],
    )
    ch['deeds'].append(entry)
    ch['deeds'] = ch['deeds'][-25:]

    # Settle active Nemesis if quest targeted one
    nemesis_settled = False
    if nemesis_id:
        for nem in ch['nemeses']:
            if isinstance(nem, dict) and nem.get('nemesis_id') == nemesis_id:
                nem['encounters'] = _safe_int(nem.get('encounters'), 0, minimum=0) + 1
                nem['status'] = 'defeated'
                nemesis_settled = True
                ch['deeds'].append(dict(
                    ts=round(time.time(), 1),
                    kind='nemesis_defeated',
                    title=f"Vanquished {nem.get('name')}",
                    planet=str(planet or nem.get('planet') or 'Galaxy'),
                    faction_id=str(faction_id or nem.get('faction_id') or ''),
                    outcome='defeated',
                    alignment_delta=0,
                    summary=f"Ended feud with {nem.get('name')} ({nem.get('grudge')})"[:140],
                ))
                ch['deeds'] = ch['deeds'][-25:]

    forged = None
    if low_k == 'faction_defected':
        forged = maybe_forge_nemesis(
            prec, cause='defection', planet=planet, faction_id=faction_id,
            grudge=f"Betrayed {faction_id or 'former allies'} on {planet}", rng=rng,
        )
    elif low_k in ('bribed', 'false_verdict'):
        forged = maybe_forge_nemesis(
            prec, cause=low_k, planet=planet, faction_id=faction_id,
            grudge=f"Exposed corruption over '{title or 'a case'}' on {planet}", rng=rng,
        )
    elif low_k == 'spared_thief':
        forged = maybe_forge_nemesis(
            prec, cause='mercy', planet=planet, faction_id=faction_id,
            grudge=f"Humiliated & spared during '{title or 'a confrontation'}'", rng=rng,
        )

    destiny_update = destiny_mod.apply_deed_to_player(prec, low_k, outcome=outcome)
    if nemesis_settled:
        nem_update = destiny_mod.apply_deed_to_player(prec, 'nemesis_defeated', outcome='defeated')
        if nem_update.get('changed'):
            destiny_update = nem_update

    act = recompute_act(prec)
    return dict(act=act, deed=entry, forged_nemesis=forged, destiny_update=destiny_update)


def record_archetype_seen(prec: dict, archetype: str) -> None:
    if not isinstance(prec, dict) or not archetype or archetype == 'faction_induction':
        return
    ch = ensure_chronicle(prec)
    hist = list(ch.get('recent_archetypes') or ())
    if not hist or hist[-1] != archetype:
        hist.append(str(archetype))
    hist = hist[-4:]
    ch['recent_archetypes'] = hist
    prec['recent_archetypes'] = hist


def _pick_rival_label(prec: dict, zone_spec) -> tuple[str, str]:
    affs = list(prec.get('affiliations') or ())
    if affs:
        fid = affs[0]
        fspec = factions_mod.FACTION_BY_ID.get(fid)
        rivals = factions_mod.effective_rivals(fid)
        r_name = factions_mod.FACTION_BY_ID[rivals[0]].name if rivals and rivals[0] in factions_mod.FACTION_BY_ID else 'Rival Syndicate'
        return (fspec.name if fspec else fid), r_name
    fid, flbl = dq_mod._default_faction_for_planet(getattr(zone_spec, 'planet', 'Taris'))
    rivals = factions_mod.effective_rivals(fid)
    r_name = factions_mod.FACTION_BY_ID[rivals[0]].name if rivals and rivals[0] in factions_mod.FACTION_BY_ID else 'Local Raiders'
    return flbl, r_name


def _matches_storylet_gates(spec: StoryletSpec, prec: dict, ch: dict) -> bool:
    act = _safe_int(ch.get('act'), 1, minimum=1, maximum=4)
    if not (spec.min_act <= act <= spec.max_act):
        return False
    band = alignment_band_of(prec.get('alignment', 50))
    if spec.alignment_band != 'any' and spec.alignment_band != band:
        return False
    if spec.requires_nemesis and not active_nemeses(prec):
        return False
    if spec.requires_affiliation and not (prec.get('affiliations') or ()):
        return False
    if spec.requires_class_group != 'any' and spec.requires_class_group != class_group_of(prec):
        return False
    if spec.requires_trait and _safe_int((ch.get('traits') or {}).get(spec.requires_trait), 0) <= 0:
        return False
    return True


def _score_storylet(spec: StoryletSpec, prec: dict, ch: dict, *, preferred_archetypes=()) -> float:
    score = 1.0
    if spec.requires_nemesis and active_nemeses(prec):
        score += 4.0
    if spec.alignment_band != 'any':
        score += 2.2
    if spec.requires_class_group != 'any':
        score += 1.6
    if spec.requires_trait:
        score += 2.0
    if spec.tier == 'personal_arc':
        score += 1.5
    if preferred_archetypes and spec.archetype in preferred_archetypes:
        score += 1.8
    recent_s = set(ch.get('recent_storylets') or ())
    recent_a = set(ch.get('recent_archetypes') or ())
    if spec.storylet_id in recent_s:
        score -= 5.0
    if spec.archetype in recent_a:
        score -= 3.5
    # Pacing balance: occasionally elevate a grounded trivial errand so world feels lived-in
    pacing = _safe_int(ch.get('pacing_counter'), 0, minimum=0)
    if pacing % 3 == 2 and spec.tier == 'trivial':
        score += 2.5
    return score


class StoryDirector:
    """Selects emergent, character-tailored storylets + trivial errands grounded to playable stage graphs."""

    @staticmethod
    def compose_offers_for_player(prec: dict, zone_spec, *, player_name: str = 'Traveller',
                                  player_level: int = 1, planet_hunting_zone=None, rng=None,
                                  zone_owner: str = '', galaxy_mode: str = '') -> list[dict]:
        r = rng or random.Random()
        ch = ensure_chronicle(prec)
        affs = [str(f).strip().lower() for f in (prec.get('affiliations') or ()) if str(f).strip().lower() in factions_mod.FACTION_BY_ID]
        pref_fid = str(prec.get('active_conquest_faction') or '').strip().lower()
        fid = pref_fid if pref_fid in affs else (affs[-1] if affs else '')
        csnap = factions_mod.career_snapshot_for_player(prec, fid) if fid else {}
        pref_archs = tuple(csnap.get('preferred_archetypes') or ())

        eligible = [s for s in STORYLETS if _matches_storylet_gates(s, prec, ch)]
        if not eligible:
            eligible = [s for s in STORYLETS if not s.requires_nemesis and not s.requires_affiliation]
        eligible.sort(
            key=lambda sp: (_score_storylet(sp, prec, ch, preferred_archetypes=pref_archs), r.random()),
            reverse=True,
        )
        lead_spec = eligible[0]

        origin_zid = str(prec.get('starting_zone') or getattr(zone_spec, 'zone_id', 'tar_m02aa'))
        origin_z = sandbox_mod.ZONE_BY_ID.get(origin_zid)
        origin_name = origin_z.planet if origin_z is not None else getattr(zone_spec, 'planet', 'Taris')
        faction_name, rival_name = _pick_rival_label(prec, zone_spec)
        nems = active_nemeses(prec)
        top_nem = nems[0] if nems else None
        ctx_vars = dict(
            player=player_name or 'Traveller',
            planet=getattr(zone_spec, 'planet', 'Taris'),
            origin=origin_name,
            faction=faction_name,
            rival_faction=rival_name,
            nemesis=(top_nem['name'] if top_nem else 'Unknown Rival'),
            grudge=(top_nem['grudge'] if top_nem else 'Unsettled score'),
        )
        # Avoid steering low-level players into hunting zones above their reach (BUG #267).
        eff_hunt = planet_hunting_zone
        if isinstance(eff_hunt, str) and eff_hunt.strip():
            hz_id = eff_hunt.strip().lower()
            if hz_id in sandbox_mod.ZONE_BY_ID:
                from . import leads as leads_mod
                eff_gm = str(galaxy_mode or '').strip().lower() or (
                    'k2' if str(getattr(zone_spec, 'game_id', 'k1') or 'k1').lower() == 'k2' else 'k1'
                )
                if not leads_mod.zone_reachable(hz_id, player_level, eff_gm):
                    eff_hunt = getattr(zone_spec, 'zone_id', hz_id)

        lead_q = dq_mod.build_deterministic_quest(
            zone_spec,
            lead_spec.archetype,
            player_level=player_level,
            rng=r,
            planet_hunting_zone=eff_hunt,
        )
        lead_q['storylet_id'] = lead_spec.storylet_id
        lead_q['quest_tier'] = lead_spec.tier
        dest_rec = prec.get('destiny') if isinstance(prec.get('destiny'), dict) else {}
        if (
            lead_spec.storylet_id in ('act4_nemesis_final_settlement', 'act4_old_republic_reckoning')
            and dest_rec.get('id')
            and not dest_rec.get('fulfilled')
        ):
            lead_q['is_final_destiny'] = True
        if lead_spec.title_tpl:
            lead_q['title'] = dq_mod._clip(lead_spec.title_tpl.format(**ctx_vars), 64)
        if lead_spec.briefing_tpl:
            lead_q['briefing'] = dq_mod._clip(lead_spec.briefing_tpl.format(**ctx_vars), 240)
        if lead_spec.requires_nemesis and top_nem is not None:
            lead_q['nemesis_id'] = top_nem['nemesis_id']
            lead_q['target_name'] = dq_mod._clip(top_nem['name'], 32)
            lead_q['target_tpl'] = top_nem['tpl_k2'] if getattr(zone_spec, 'game_id', 'k1') == 'k2' else top_nem['tpl_k1']
            st0 = dq_mod.current_stage(lead_q)
            if isinstance(st0, dict) and st0.get('meta'):
                st0['meta']['target_name'] = lead_q['target_name']
                st0['meta']['target_tpl'] = lead_q['target_tpl']

        ch['pacing_counter'] = _safe_int(ch.get('pacing_counter'), 0, minimum=0) + 1
        ch['recent_storylets'] = (list(ch.get('recent_storylets') or ()) + [lead_spec.storylet_id])[-6:]

        # Fill remaining 2 board slots from unseen archetypes prioritizing variety, Doctrine & trivial pacing
        avoid = list(ch.get('recent_archetypes') or ())[-4:] + [lead_q['archetype']]
        extra_archs = dq_mod.select_next_archetypes(
            avoid,
            count=2,
            rng=r,
            prefer_tiers=('contract', 'trivial') if lead_spec.tier != 'trivial' else ('meaningful', 'contract'),
            preferred_archetypes=pref_archs,
        )
        offers = [lead_q]
        for arch in extra_archs:
            if arch == lead_q['archetype']:
                continue
            offers.append(dq_mod.build_deterministic_quest(
                zone_spec,
                arch,
                player_level=player_level,
                rng=r,
                planet_hunting_zone=eff_hunt,
            ))
        for off in offers:
            dq_mod.decorate_quest_for_doctrine_and_conquest(
                off, faction_id=fid, career_snapshot=csnap, zone_owner=zone_owner,
            )
        return offers[:3]


def _induction_status_for_npc(daemon, npc_rec: dict, pname: str, prec: dict, lvl: int, *,
                              has_item_map: dict[str, bool] | None = None) -> dict:
    fid = str(npc_rec.get('faction_id') or '').strip().lower()
    order = {'jedi': 'jedi_order', 'sith': 'sith_academy'}.get(str(npc_rec.get('role') or ''))
    if not fid and order:
        gmode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1')
        lead = factions_mod.format_faction_lore_lead(factions_mod.FACTION_BY_ID[order], galaxy_mode=gmode)
        # The NPC's own words: models tend to repeat this field as it stands.
        return dict(status='none', faction_id='', detail=lead)
    if not fid or npc_rec.get('role') != 'leader':
        return dict(status='none', faction_id='', detail='I take no recruits myself.')
    fspec = factions_mod.FACTION_BY_ID.get(fid)
    if fspec is None:
        return dict(status='none', faction_id='', detail='Unknown faction.')
    affs = list(prec.get('affiliations') or ())
    if fid in affs:
        rep_map = prec.get('reputation') if isinstance(prec.get('reputation'), dict) else {}
        rep = _safe_int(rep_map.get(fid), 0)
        return dict(status='already_member', faction_id=fid, detail=f'Already sworn into {fspec.name} ({rep} rep).')
    conflicts = factions_mod.check_join_conflicts(fspec, affs)
    if conflicts:
        rnames = ', '.join(c.name for c in conflicts)
        return dict(status='rival_conflict', faction_id=fid, detail=f'Blocked by rival conflict with {rnames}.')
    if fid == 'mandalorians' and prec.get('awakened'):
        return dict(status='force_locked_out', faction_id=fid, detail='Force-awakened spacers cannot join the Mandalorian Clans.')
    if fid in ('jedi_order', 'sith_academy'):
        if prec.get('nonforce_locked') or prec.get('advanced_class') in ('commando', 'bounty_hunter', 'tech_specialist'):
            return dict(status='nonforce_locked', faction_id=fid, detail='Committed non-Force specialists cannot awaken.')
        req_lvl = _safe_int(getattr(getattr(daemon, 'config', None), 'jedi_unlock_level', 8), 8, minimum=1)
        if lvl < req_lvl:
            return dict(status='level_locked', faction_id=fid, detail=f'Requires Level {req_lvl} (currently Lv {lvl}).')
    active_ind = next(
        (
            q for q in (prec.get('active_dynamic_quests') or ())
            if isinstance(q, dict) and not q.get('completed') and q.get('faction_induction_id') == fid
        ),
        None,
    )
    if active_ind is not None:
        st = dq_mod.current_stage(active_ind) or {}
        if st.get('kind') == 'return_turnin':
            req_tpl, req_lbl = dq_mod.quest_requires_item(active_ind)
            has_it = bool((has_item_map or {}).get(active_ind.get('qid', ''), False))
            if has_it or not req_tpl:
                return dict(status='ready_turnin', faction_id=fid, qid=active_ind.get('qid'),
                            detail=f"Holding {req_lbl or 'proof'} — ready to swear oath to {fspec.name}.")
            return dict(status='active_stage', faction_id=fid, qid=active_ind.get('qid'),
                        detail=f"Missing {req_lbl} ({req_tpl}) in inventory for {fspec.name} turn-in.")
        return dict(status='active_stage', faction_id=fid, qid=active_ind.get('qid'),
                    detail=f"In progress: {st.get('label') or active_ind.get('title')}.")
    ind = factions_mod.induction_for_faction(fid)
    return dict(
        status='eligible',
        faction_id=fid,
        detail=(f"Eligible to start '{ind.title}' for {fspec.name}." if ind else f'Eligible for {fspec.name}.'),
    )


def _contract_where(daemon, q: dict) -> str:
    """Where a contract leads and how to get there from here, in the world's own words (GUIDE-3)."""
    tz = str((q or {}).get('target_zone') or '').strip().lower()
    zs = sandbox_mod.ZONE_BY_ID.get(tz)
    here = getattr(getattr(daemon, 'zone', None), 'zone_id', '')
    if zs is None:
        return ''
    from . import leads as leads_mod
    place = zs.label.split(' — ')[-1].split(' - ')[-1].strip()
    way = leads_mod.route_words(here, tz)
    if way == 'right here':
        return f'here in {place}'
    return f'{place} on {zs.planet}; way there: {way}'


def build_npc_ground_truth_dossier(daemon, npc_rec: dict, pname: str, guest_entry: dict, speech: str,
                                   *, check_inventory_fn=None, embed_fn=None, tone_override=None) -> dict:
    """Compile exact, canonical server ground truth for LLM + PDVA validation."""
    prec = daemon._ensure_player(pname)
    ch = ensure_chronicle(prec)
    lvl = _safe_int(daemon._effective_level(guest_entry), 1, minimum=1) if hasattr(daemon, '_effective_level') else _safe_int(prec.get('last_level'), 1, minimum=1)
    npc_name = str(npc_rec.get('name') or 'Arbiter')
    npc_role = str(npc_rec.get('role') or 'npc')
    fid = str(npc_rec.get('faction_id') or '').strip().lower()
    active_list = [q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed')]
    inv_checker = check_inventory_fn or getattr(daemon, '_check_quest_inventory_item', None)

    has_item_map = {}
    active_summaries = []
    for q in active_list:
        qid = str(q.get('qid') or '')
        st = dq_mod.current_stage(q) or {}
        req_tpl, req_lbl = dq_mod.quest_requires_item(q)
        has_item = False
        if req_tpl and callable(inv_checker):
            try:
                has_item, _cnt = inv_checker(guest_entry, pname, req_tpl)
            except Exception:
                has_item = False
        has_item_map[qid] = bool(has_item)
        active_summaries.append(dict(
            qid=qid,
            archetype=q.get('archetype'),
            title=q.get('title'),
            faction_induction_id=q.get('faction_induction_id', ''),
            stage_index=_safe_int(q.get('stage_index'), 0, minimum=0),
            stage_kind=st.get('kind') or 'legacy',
            stage_label=st.get('label') or f"{q.get('progress', 0)}/{q.get('target_count', 1)}",
            requires_item=req_tpl,
            requires_item_label=req_lbl,
            has_required_item=bool(has_item),
            patron_name=q.get('patron_name', ''),
            where=_contract_where(daemon, q),
        ))

    ind_status = _induction_status_for_npc(daemon, npc_rec, pname, prec, lvl, has_item_map=has_item_map)
    offers = list(getattr(daemon, 'board_offers', ()) or ())
    if not offers and getattr(daemon.zone, 'zone_id', '') != sandbox_mod.EBON_HAWK_ZONE_ID:
        cmgr = getattr(daemon, 'conquest_mgr', None)
        t_snap = cmgr.get_territory(daemon.zone.zone_id) if cmgr is not None else None
        gm = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', '') or '').strip().lower()
        offers = StoryDirector.compose_offers_for_player(
            prec, daemon.zone, player_name=pname, player_level=lvl,
            planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(daemon.zone.planet),
            rng=daemon.rng,
            zone_owner=str((t_snap or {}).get('owner') or ''),
            galaxy_mode=gm,
        )
        daemon.board_offers = offers

    rival_conflicts = []
    for af in (prec.get('affiliations') or ()):
        for rid, rval in factions_mod.active_rival_conflicts(prec, af):
            rival_conflicts.append(f'{rid}({rval})')

    rep_opinions = prec.get('npc_opinions') if isinstance(prec.get('npc_opinions'), dict) else {}
    p_align = _safe_int(prec.get('alignment'), 50)
    dossier = dict(
        zone_id=getattr(daemon.zone, 'zone_id', ''),
        zone_label=getattr(daemon.zone, 'label', ''),
        planet=getattr(daemon.zone, 'planet', ''),
        speech=str(speech or ''),
        npc=dict(
            id=_safe_int(npc_rec.get('id'), 0, minimum=0),
            name=npc_name,
            role=npc_role,
            title=str(npc_rec.get('title') or npc_role),
            faction_id=fid,
            opinion=_safe_int(rep_opinions.get(npc_name), 0),
            memory=list((ch.get('npc_memory') or {}).get(npc_name, ())[-3:]),
            message=str(npc_rec.get('message') or '')[:300],
        ),
        player=dict(
            name=pname,
            level=lvl,
            class_key=str(prec.get('class_key') or 'soldier'),
            alignment=p_align,
            alignment_band=alignment_band_of(p_align),
            affiliations=list(prec.get('affiliations') or ()),
            rival_conflicts=rival_conflicts,
            awakened=bool(prec.get('awakened')),
            act=_safe_int(ch.get('act'), 1, minimum=1, maximum=4),
            act_title=str(ch.get('act_title') or ACT_TITLES[1]),
            recent_deeds=[d.get('summary') or d.get('title', '') for d in (ch.get('deeds') or ())[-3:] if isinstance(d, dict)],
            came_because=(daemon._lead_note_for_npc(pname, npc_rec, guest_entry)
                          if hasattr(daemon, '_lead_note_for_npc') else ''),
            active_nemeses=[f"{n.get('name')} ({n.get('grudge')})" for n in active_nemeses(prec)],
        ),
        world_news=(daemon._news_fact_for_talk(npc_rec.get('pos')) if hasattr(daemon, '_news_fact_for_talk') else ''),
        induction_status=ind_status,
        active_quests=active_summaries,
        available_offers=[
            dict(idx=i, qid=o.get('qid'), archetype=o.get('archetype'),
                 quest_tier=o.get('quest_tier', 'contract'), title=o.get('title'), briefing=o.get('briefing'))
            for i, o in enumerate(offers[:3])
        ],
    )
    listener = (guest_entry.get('guest') or {}).get('position') if isinstance(guest_entry, dict) else None
    card = area_mod.build_area_card(daemon, from_pos=listener or npc_rec.get('pos'))
    dossier['area_card'] = card
    dossier['area_text'] = area_mod.format_area_card(card)
    tone = dict(tone_override) if isinstance(tone_override, dict) else dec_mod.read_player_tone(speech)
    dossier['tone'] = tone
    npc_key = cards_mod.sanitize_npc_key(npc_rec.get('tag') or f"{fid or 'ind'}_{npc_name}")
    dossier['npc_key'] = npc_key
    hub_sim = getattr(daemon, 'hub_memory_sim', None)
    if hub_sim is not None and str(npc_role or '').strip().lower() != 'secret':
        try:
            sim_ctx = hub_sim.query_dialogue_context(
                npc_key,
                question=str(speech or ''),
                player_name=pname,
                max_chars=200,
                npc_role=npc_role,
                daemon=daemon,
            )
            if isinstance(sim_ctx, dict) and sim_ctx.get('summary'):
                dossier['sim_witness_context'] = str(sim_ctx['summary'])
                dossier['sim_witness_meta'] = sim_ctx
        except Exception:
            pass
    npc_cards = getattr(daemon, 'npc_cards', None)
    if npc_cards is not None:
        card = npc_cards.load_or_mint(
            npc_key,
            name=npc_name,
            role=npc_role,
            faction_id=fid,
            zone_id=dossier['zone_id'],
        )
        rag = cards_mod.NpcRoleRag(embed_fn=embed_fn)
        recalled = rag.retrieve(card, speech, top_k=3)
        dnd_band = dec_mod.compute_dnd_band(card, pname, tone, player_level=lvl)
        cmgr = getattr(daemon, 'conquest_mgr', None)
        terr_snap = cmgr.get_territory(dossier['zone_id']) if cmgr is not None else None
        dossier['npc_key'] = npc_key
        dossier['npc_card'] = card
        dossier['recalled_memories'] = recalled
        dossier['rag_embed_calls'] = rag.embed_calls
        dossier['dnd_band'] = dnd_band
        dossier['can_adjust_tariff'] = npc_role in ('quartermaster', 'leader', 'commander')
        dossier['is_contestable_zone'] = bool(terr_snap)
        dossier['zone_owner'] = str((terr_snap or {}).get('owner') or '')
        dossier['zone_challenger'] = str((terr_snap or {}).get('challenger') or '')
        dossier['capture_progress'] = _safe_float((terr_snap or {}).get('progress'), 0.0, minimum=0.0)
        compiled = compiler_mod.compile_npc_prompt(dossier, max_chars=2200)
        dossier['compiled_prompt'] = compiled['system_prompt']
        dossier['prompt_telemetry'] = {
            'included_blocks': compiled['included_blocks'],
            'skipped_reasons': compiled['skipped_reasons'],
            'char_count': compiled['char_count'],
            'est_tokens': compiled['est_tokens'],
        }
    return dossier


def enrich_dossier_with_live_ai(dossier: dict, router, speech: str, *, read_tone: bool = False) -> dict:
    """Refresh semantic memory recall (`NpcRoleRag` + embedder) and optional pre-turn ToneRead on worker thread."""
    if not isinstance(dossier, dict) or router is None:
        return dossier
    has_live = callable(getattr(router, 'has_live_backend', None)) and router.has_live_backend()
    if not has_live:
        return dossier
    has_room = True if not callable(getattr(router, 'has_hourly_room', None)) else router.has_hourly_room('npc')
    if not has_room:
        return dossier
    text = str(speech or '').strip()
    if read_tone and text and callable(getattr(router, 'classify_player_tone', None)):
        dossier['tone'] = router.classify_player_tone(text, fallback=dossier.get('tone'))
        dossier['live_tone_pending'] = False
    else:
        dossier['live_tone_pending'] = True
    card = dossier.get('npc_card')
    if isinstance(card, dict):
        has_mem = bool(card.get('mem_prose') or card.get('world_memories') or card.get('ledger'))
        embed_fn = getattr(router, 'embed', None)
        if text and has_mem and callable(embed_fn):
            rag = cards_mod.NpcRoleRag(embed_fn=embed_fn)
            dossier['recalled_memories'] = rag.retrieve(card, text, top_k=3)
            dossier['rag_embed_calls'] = int(rag.embed_calls)
        pl = dossier.get('player') or {}
        pname = str(pl.get('name') or 'Traveller')
        lvl = _safe_int(pl.get('level'), 1, minimum=1)
        dossier['dnd_band'] = dec_mod.compute_dnd_band(card, pname, dossier.get('tone') or {}, player_level=lvl)
        compiled = compiler_mod.compile_npc_prompt(dossier, max_chars=2200)
        dossier['compiled_prompt'] = compiled['system_prompt']
        dossier['prompt_telemetry'] = {
            'included_blocks': compiled['included_blocks'],
            'skipped_reasons': compiled['skipped_reasons'],
            'char_count': compiled['char_count'],
            'est_tokens': compiled['est_tokens'],
        }
    return dossier


def build_offline_npc_pdva(dossier: dict, speech: str) -> dict:
    """Build a 100% grounded deterministic PDVA turn when LLM is offline or times out."""
    npc = dossier.get('npc') or {}
    player = dossier.get('player') or {}
    ind = dossier.get('induction_status') or {}
    active = dossier.get('active_quests') or []
    offers = dossier.get('available_offers') or []
    npc_name = str(npc.get('name') or 'Arbiter')
    role = str(npc.get('role') or '')
    low = str(speech or '').lower()

    # Priority 1: turn-in readiness for active induction or local quest
    ready_q = next((q for q in active if q.get('stage_kind') == 'return_turnin' and (q.get('has_required_item') or not q.get('requires_item'))), None)
    if ready_q and (npc_name == ready_q.get('patron_name') or role in ('leader', 'quest_broker')):
        if ready_q.get('faction_induction_id'):
            return dict(
                reply=f"You brought the proof intact, {player.get('name')}. Step forward and claim your standing.",
                npc_bark='Your trial is complete.',
                proposed_action='complete_induction',
                offer_index=-1,
                mood='respectful',
            )
        return dict(
            reply=f"Contract verified, {player.get('name')} — hand over the recovered gear and take your pay.",
            npc_bark='Good work. Hand it over.',
            proposed_action='check_turnin',
            offer_index=-1,
            mood='warm',
        )

    # Priority 2: HQ Leader lore induction inquiry or eligible start
    ind_st = ind.get('status')
    if role == 'leader' and ind.get('faction_id'):
        if ind_st == 'eligible' and any(w in low for w in ('join', 'trial', 'initiate', 'induct', 'prove', 'pledge', 'ready', 'work', 'quest')):
            return dict(
                reply=str(ind.get('detail') or 'Your trial begins now. Prove your worth in the field.'),
                npc_bark='Begin your trial.',
                proposed_action='start_induction',
                offer_index=-1,
                mood='cautious',
            )
        if ind_st in ('level_locked', 'rival_conflict', 'force_locked_out', 'nonforce_locked', 'already_member', 'active_stage'):
            return dict(
                reply=str(ind.get('detail') or f"{npc_name} weighs your standing calmly."),
                npc_bark='',
                proposed_action='none',
                offer_index=-1,
                mood='cautious',
            )

    # Priority 3: Board / Storylet pitch if asking for work
    if offers and (role == 'quest_broker' or dq_mod.looks_like_quest_inquiry(low) or any(w in low for w in ('story', 'lead', 'errand', 'job', 'bounty'))):
        top = offers[0]
        return dict(
            reply=f"Listen closely, {player.get('name')}: '{top['title']}' needs doing. The job board has the details.",
            npc_bark='Check the board if you want work.',
            proposed_action='offer_storylet',
            offer_index=0,
            mood='conspiratorial',
        )

    card = dossier.get('area_card') or {}
    if role == 'greeter' and card.get('places'):
        return dict(
            reply=area_mod.fallback_directions(card, str(player.get('name') or 'traveller'))[:220],
            npc_bark='',
            proposed_action='none',
            offer_index=-1,
            mood='warm',
        )
    deeds = player.get('recent_deeds') or []
    deed_ref = f" Word of '{deeds[-1]}' reached {dossier.get('planet')}." if deeds else ''
    return dict(
        reply=f"{dossier.get('planet')} keeps moving, {player.get('name')} ({player.get('act_title')}).{deed_ref}"[:220],
        npc_bark='',
        proposed_action='none',
        offer_index=-1,
        mood='respectful',
    )


CHAT_WIRE_MAX_CHARS = 176
CHAT_WIRE_MAX_BYTES = 196


def _clip_chat(text: str, max_chars: int, max_bytes: int = CHAT_WIRE_MAX_BYTES) -> str:
    """Clip chat text to fit both `_say` char caps and C++ `kMaxChatBytes` UTF-8 byte caps."""
    chars = max(0, int(max_chars))
    bcap = max(0, int(max_bytes))
    if chars == 0 or bcap == 0:
        return ''
    out = dq_mod._clip(str(text or ''), chars)
    while out and len(out.encode('utf-8')) > bcap:
        nxt = dq_mod._clip(out[:-1], max(0, len(out) - 1))
        out = nxt if len(nxt) < len(out) else out[:-1]
    return out


def _append_chat_tag(reply: str, full_tag: str, short_tag: str,
                     max_chars: int, max_bytes: int) -> str:
    """Append a grounded contract/hint suffix while keeping `[npc] reply` within chat wire limits."""
    tag = full_tag
    if len(tag) > max_chars - 28 or len(tag.encode('utf-8')) > max_bytes - 28:
        tag = short_tag
    head = _clip_chat(
        reply,
        max(24, max_chars - len(tag)),
        max(24, max_bytes - len(tag.encode('utf-8'))),
    )
    return f"{head}{tag}" if head else tag.strip()


def validate_and_apply_pdva(daemon, npc_rec: dict, pname: str, guest_entry: dict,
                            pdva_result: dict, dossier: dict) -> dict:
    """Validate LLM-proposed NPC action strictly against server ground truth BEFORE mutating any state."""
    from .mmo_server import admission
    if admission.service_blocked(daemon, pname):
        return dict(ok=False, reply='', applied_action='none', rejected_reason='transit_blocked')
    res = dict(pdva_result or {})
    action = str(res.get('proposed_action') or 'none').strip()
    npc_name = str(npc_rec.get('name') or 'Arbiter')
    prefix = f"[{npc_name}] "
    max_body_chars = max(60, CHAT_WIRE_MAX_CHARS - len(prefix))
    max_body_bytes = max(60, CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
    reply = _clip_chat(str(res.get('reply') or '').strip(), max_body_chars, max_body_bytes) or f"{npc_name}: Keep your wits sharp."
    bark = dq_mod._clip(str(res.get('npc_bark') or '').strip(), 84)
    role = str(npc_rec.get('role') or '')
    fid = str(npc_rec.get('faction_id') or '').strip().lower()
    prec = daemon._ensure_player(pname, mark_dirty=True)
    ch = ensure_chronicle(prec)

    applied = 'none'
    rejected_reason = ''
    ind_state = (dossier.get('induction_status') or {}).get('status')

    if action == 'start_induction':
        if role == 'leader' and fid and ind_state == 'eligible' and hasattr(daemon, '_start_faction_induction'):
            out_ind = daemon._start_faction_induction(guest_entry, fid)
            if out_ind.get('started'):
                applied = 'start_induction'
            else:
                rejected_reason = str(out_ind.get('reason') or 'induction_blocked')
        else:
            rejected_reason = str((dossier.get('induction_status') or {}).get('detail') or 'Not eligible for faction induction here.')
    elif action in ('complete_induction', 'check_turnin'):
        active_list = [q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed')]
        turnin_q = next(
            (
                q for q in active_list
                if (dq_mod.current_stage(q) or {}).get('kind') == 'return_turnin'
                and (not q.get('faction_induction_id') or q.get('faction_induction_id') == fid)
            ),
            None,
        )
        if turnin_q is not None and hasattr(daemon, '_handle_dynamic_quest_turnin'):
            ok_ti, ti_msg = daemon._handle_dynamic_quest_turnin(pname, guest_entry, turnin_q)
            if ok_ti:
                applied = action
            else:
                rejected_reason = ti_msg
                reply = _clip_chat(ti_msg, max_body_chars, max_body_bytes)
        else:
            rejected_reason = 'No contract is ready for turn-in here yet.'
    elif action == 'offer_storylet':
        offers = list(getattr(daemon, 'board_offers', ()) or ())
        idx = _safe_int(res.get('offer_index'), -1)
        if 0 <= idx < len(offers):
            applied = 'offer_storylet'
            if offers[idx]['title'] not in reply and 'job board' not in reply.lower():
                reply = _append_chat_tag(
                    reply,
                    f" It's on the job board: {offers[idx]['title'][:42]}.",
                    " It's on the job board.",
                    max_body_chars,
                    max_body_bytes,
                )
        else:
            rejected_reason = 'Invalid offer_index outside live board.'
    elif action == 'open_board':
        raw_cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        cid = _safe_int(raw_cid, -1)
        if cid >= 0 and hasattr(daemon, '_open_job_board_menu'):
            daemon._open_job_board_menu(cid, pname, guest_entry)
            applied = 'open_board'
        else:
            rejected_reason = 'Client GUI menu unavailable.'
    elif action == 'none':
        offers = list(getattr(daemon, 'board_offers', ()) or ())
        speech_txt = str(dossier.get('speech') or '')
        if (
            offers
            and (role == 'quest_broker' or dq_mod.looks_like_quest_inquiry(speech_txt))
            and not any(str(o.get('title') or '') in reply for o in offers if o.get('title'))
            and 'job board' not in reply.lower()
        ):
            reply = _append_chat_tag(
                reply,
                f" The job board has work: {str(offers[0].get('title') or '')[:42]}.",
                " The job board has work.",
                max_body_chars,
                max_body_bytes,
            )

    if action in ('start_induction', 'complete_induction', 'check_turnin') and rejected_reason:
        reply = _clip_chat(rejected_reason, max_body_chars, max_body_bytes)
        bark = ''

    # Emit grounded chat + optional NPC overhead bark
    daemon._say(f"{prefix}{reply}")
    npc_id = _safe_int(npc_rec.get('id'), 0, minimum=0)
    clean_bark = ' '.join(str(bark or '').split())
    if clean_bark and npc_id > 0 and hasattr(daemon, '_sandbox_op'):
        try:
            daemon._sandbox_op('npc_bark', npc_id, -1, 0, '3.5', clean_bark)
        except RuntimeError:
            pass

    mem_bucket = list((ch.get('npc_memory') or {}).get(npc_name, ()))
    mem_entry = dq_mod._clip(f"Said: '{str(dossier.get('speech') or '')[:50]}' -> {applied}", 110)
    mem_bucket.append(mem_entry)
    ch.setdefault('npc_memory', {})[npc_name] = mem_bucket[-3:]

    npc_cards = getattr(daemon, 'npc_cards', None)
    npc_key = str(dossier.get('npc_key') or '') or cards_mod.sanitize_npc_key(npc_rec.get('tag') or f"{fid or 'ind'}_{npc_name}")
    pt = str(res.get('player_tone') or '').strip().lower()
    if pt in dec_mod.TONE_VALUES:
        sim_tone = dec_mod.explicit_tone(pt, source='model')
        sim_tone['prompt_version'] = dec_mod.TONE_READ_PROMPT_V
        dossier['tone'] = sim_tone
        dossier['live_tone_pending'] = False
    else:
        sim_tone = dossier.get('tone') or dec_mod.read_player_tone(dossier.get('speech') or '')
    if npc_cards is not None and npc_key:
        card = npc_cards.load_or_mint(npc_key, name=npc_name, role=role, faction_id=fid, zone_id=str(dossier.get('zone_id') or ''))
        tone = sim_tone
        if pt in dec_mod.TONE_VALUES:
            pl_lvl = _safe_int((dossier.get('player') or {}).get('level'), 1, minimum=1)
            dossier['dnd_band'] = dec_mod.compute_dnd_band(card, pname, tone, player_level=pl_lvl)
        if rejected_reason:
            cards_mod.record_rejection_receipt(card, rejected_reason, action=action)
        trust_delta = 3 if applied not in ('none', '') else (-10 if tone.get('hostility', 0) >= 35 else (2 if tone.get('respect') else 0))
        fear_delta = 6 if tone.get('threat', 0) > 0 else 0
        cards_mod.update_player_relation(card, pname, trust_delta=trust_delta, fear_delta=fear_delta)
        cards_mod.append_prose_memory(card, f"{pname}: {str(dossier.get('speech') or '')[:60]} -> {applied}", importance=0.55)
        npc_cards.save(card, keep_player=pname)
        if (tone.get('threat') or tone.get('insult')) and fid:
            peers, superiors = [], []
            for hrec in (getattr(daemon, 'hub_legends', None) or {}).values():
                if not isinstance(hrec, dict) or str(hrec.get('faction_id') or '').strip().lower() != fid:
                    continue
                hkey = cards_mod.sanitize_npc_key(hrec.get('tag') or f"{fid}_{hrec.get('name')}")
                if hkey == npc_key:
                    continue
                if hrec.get('role') in ('leader', 'commander') and role != 'leader':
                    superiors.append(hkey)
                else:
                    peers.append(hkey)
            if peers or superiors:
                gossip_mod.propagate_mess_talk(
                    npc_cards,
                    npc_key,
                    player_name=pname,
                    rumor_text=f"{pname} threatened or insulted {npc_name}",
                    tone=tone,
                    peer_keys=peers,
                    superior_keys=superiors,
                )

    hub_sim = getattr(daemon, 'hub_memory_sim', None)
    if hub_sim is not None and npc_key and str(role or '').strip().lower() != 'secret':
        sim_peers: list[str] = []
        is_hostile = (
            int(sim_tone.get('threat') or 0) > 0
            or int(sim_tone.get('insult') or 0) > 0
            or int(sim_tone.get('hostility') or 0) >= 35
        )
        if is_hostile:
            for hrec in (getattr(daemon, 'hub_legends', None) or {}).values():
                if not isinstance(hrec, dict):
                    continue
                hfid = str(hrec.get('faction_id') or '').strip().lower()
                if fid and hfid != fid:
                    continue
                if not fid and hfid:
                    continue
                raw_htag = str(hrec.get('tag') or f"{fid or 'ind'}_{hrec.get('name')}")
                if raw_htag.lower().startswith('p2lead_'):
                    continue
                hrole = str(hrec.get('role') or '').strip().lower()
                if hrole == 'secret':
                    continue
                hkey = cards_mod.sanitize_npc_key(raw_htag)
                if hkey and hkey != npc_key and hkey not in sim_peers:
                    sim_peers.append(hkey)
                    if len(sim_peers) >= 4:
                        break
        try:
            hub_sim.on_dialogue_interaction(
                daemon,
                npc_key=npc_key,
                npc_role=role,
                player_name=pname,
                tone=sim_tone,
                applied_action=applied,
                peer_keys=sim_peers,
            )
        except Exception:
            pass

    daemon._dirty_players.add(pname)
    daemon._save_players()
    return dict(ok=True, reply=reply, applied_action=applied, rejected_reason=rejected_reason)


def format_story_chronicle(prec: dict) -> str:
    from . import origins as origins_mod
    ch = ensure_chronicle(prec)
    bg_tag = origins_mod.format_background_tag(prec)
    bg_part = f"Background: {bg_tag} | " if bg_tag else ''
    dest_tag = destiny_mod.format_destiny_tag(prec)
    dest_part = f"Destiny: {dest_tag} | " if dest_tag else ''
    traits = ch.get('traits') or {}
    norm_traits = [(k, _safe_int(v, 0, minimum=0)) for k, v in traits.items()]
    top_traits = [f"{k}:{v}" for k, v in sorted(norm_traits, key=lambda kv: -kv[1]) if v > 0][:3]
    deeds = ch.get('deeds') or []
    recent_d = '; '.join(str(d.get('title') or '') for d in deeds[-3:] if isinstance(d, dict)) or 'None recorded yet'
    nems = active_nemeses(prec)
    nem_txt = ', '.join(n['name'] for n in nems) if nems else 'None'
    return (
        f"[CHRONICLE] {ch['act_title']} | {bg_part}{dest_part}Traits: {', '.join(top_traits) or 'Unformed'} | "
        f"Nemeses: {nem_txt} | Recent Deeds: {recent_d}"
    )


_ASTERISK_ACTION_RE = re.compile(r'\*[^*\n]{1,120}\*')
_ASCII_TYPO_TRANS = str.maketrans({
    '\u2014': ' - ',
    '\u2013': '-',
    '\u2011': '-',
    '\u2010': '-',
    '\u2212': '-',
    '\u2018': "'",
    '\u2019': "'",
    '\u201c': '"',
    '\u201d': '"',
    '\u2026': '...',
    '\u00a0': ' ',
})


def _clean_spoken_dialogue(text: str, speaker_name: str = '') -> str:
    """Normalize KotOR ASCII typography, strip *stage directions*, leading tags, and outer quotes."""
    raw = str(text or '').translate(_ASCII_TYPO_TRANS)
    s = _ASTERISK_ACTION_RE.sub(' ', raw)
    s = ' '.join(s.split()).strip()
    sp = ' '.join(str(speaker_name or '').translate(_ASCII_TYPO_TRANS).split()).strip()
    if s.startswith('['):
        rb = s.find(']')
        if 0 < rb <= 48:
            inner = s[1:rb].strip()
            if not sp or sp.lower() in inner.lower() or ' - ' in inner:
                s = s[rb + 1:].lstrip(' :-')
    if sp and s.lower().startswith(sp.lower() + ':'):
        s = s[len(sp) + 1:].lstrip()
    if len(s) >= 2 and s[0] == s[-1] and s[0] in ('"', "'"):
        s = s[1:-1].strip()
    return ' '.join(s.split()).strip()


def build_quest_beat_packet(daemon, quest: dict | None, speaker_name: str, speaker_role: str,
                            beat_kind: str, pname: str, guest_entry: dict | None,
                            *, extra: dict | None = None) -> dict:
    """Compile canonical engine-invented quest parameters for unscripted LLM voice-over."""
    q = quest if isinstance(quest, dict) else {}
    prec = daemon._ensure_player(pname) if hasattr(daemon, '_ensure_player') else {}
    ch = ensure_chronicle(prec)
    lvl = (
        _safe_int(daemon._effective_level(guest_entry), 1, minimum=1)
        if (guest_entry and hasattr(daemon, '_effective_level'))
        else _safe_int(prec.get('last_level'), 1, minimum=1)
    )
    st = dq_mod.current_stage(q) if q else None
    req_tpl, req_lbl = dq_mod.quest_requires_item(q) if q else ('', '')
    zone_obj = getattr(daemon, 'zone', None)
    clean_extra = {}
    for k, v in (extra or {}).items():
        if beat_kind == 'quest_briefing' and k in ('culprit_index', 'culprit_name', 'is_guilty'):
            continue
        if beat_kind == 'disputant_plea' and k in ('briefing', 'patron_briefing'):
            continue
        if isinstance(v, (list, tuple)):
            clean_extra[k] = [str(x)[:96] for x in v[:6]]
        elif isinstance(v, bool):
            clean_extra[k] = v
        elif isinstance(v, (int, float)):
            if math.isfinite(float(v)):
                clean_extra[k] = v
        elif v is not None:
            clean_extra[k] = str(v)[:180]
    bk_clean = str(beat_kind or 'quest_briefing')
    if bk_clean == 'disputant_plea':
        disps = list(q.get('disputants') or clean_extra.get('disputants') or ())
        side_idx = _safe_int(clean_extra.get('side_index'), 0, minimum=0)
        opp_idx = 1 if side_idx == 0 else 0
        opp_name = str(disps[opp_idx]) if opp_idx < len(disps) else 'the opposing delegate'
        claims = list(q.get('dispute_claims') or ())
        default_claim = (
            claims[side_idx]
            if side_idx < len(claims) and str(claims[side_idx]).strip()
            else f"{speaker_name}'s charter claim disputes {opp_name}'s tariff and dock priority"
        )
        clean_extra.setdefault('disputant_side_index', side_idx)
        clean_extra.setdefault('disputant_name', str(speaker_name or 'Delegate'))
        clean_extra.setdefault('opposing_disputant', opp_name)
        clean_extra.setdefault('side_claim', str(default_claim)[:180])
    elif bk_clean in ('confront_persuade', 'confront_buyoff'):
        clean_extra['speaker_holds_item'] = True
        clean_extra['item_transfer_direction'] = 'speaker_surrenders_item_to_player'
    briefing_text = '' if bk_clean == 'disputant_plea' else str(q.get('briefing') or '')
    return dict(
        qid=str(q.get('qid') or ''),
        archetype=str(q.get('archetype') or ('faction_induction' if clean_extra.get('faction_name') else '')),
        quest_tier=str(q.get('quest_tier') or 'contract'),
        planet=str(getattr(zone_obj, 'planet', '') or q.get('planet') or 'Galaxy'),
        zone_id=str(getattr(zone_obj, 'zone_id', '') or q.get('target_zone') or ''),
        zone_label=str(getattr(zone_obj, 'label', '') or q.get('target_zone_label') or ''),
        title=str(q.get('title') or ''),
        briefing=briefing_text,
        patron_name=str(q.get('patron_name') or ''),
        target_name=str(q.get('target_name') or ''),
        required_item_label=str(req_lbl or q.get('required_item_label') or ''),
        required_item_tpl=str(req_tpl or ''),
        stage_kind=str((st or {}).get('kind') or ''),
        stage_label=str((st or {}).get('label') or ''),
        speaker_name=str(speaker_name or 'Contact'),
        speaker_role=str(speaker_role or 'npc'),
        beat_kind=str(beat_kind or 'quest_briefing'),
        resolution_method=str(q.get('resolution_method') or clean_extra.get('resolution_method') or ''),
        doctrine_name=str(q.get('doctrine_name') or ''),
        career_stage=str(q.get('career_stage') or ''),
        conquest_stance=str(q.get('conquest_stance') or ''),
        player=dict(
            name=str(pname or 'Traveller'),
            level=int(lvl),
            class_key=str(prec.get('class_key') or 'soldier'),
            alignment_band=alignment_band_of(prec.get('alignment', 50)),
            act_title=str(ch.get('act_title') or ACT_TITLES[1]),
            affiliations=list(prec.get('affiliations') or ()),
            recent_deeds=[str(d.get('title') or '') for d in (ch.get('deeds') or ())[-3:] if isinstance(d, dict)],
            active_nemeses=[str(n.get('name') or '') for n in active_nemeses(prec)],
        ),
        extra=clean_extra,
    )


def build_offline_beat_voice(packet: dict) -> dict:
    """Deterministic fallback voice lines keyed strictly from server quest parameters."""
    bk = str(packet.get('beat_kind') or 'quest_briefing')
    pname = str((packet.get('player') or {}).get('name') or 'spacer')
    title = str(packet.get('title') or 'this contract')
    brief = str(packet.get('briefing') or '')
    item_lbl = str(packet.get('required_item_label') or 'the gear')
    tname = str(packet.get('target_name') or 'my rival')
    ex = packet.get('extra') or {}

    if bk == 'confront_attack':
        spoken = f"Try taking {item_lbl} from cold hands, {pname}!"
        bark, mood = "Not without a fight!", 'hostile'
    elif bk == 'confront_persuade':
        spoken = f"Fine, {pname}! Keep my life out of it — grab {item_lbl} from the pack and let me vanish."
        bark, mood = "Take it and walk!", 'desperate'
    elif bk == 'confront_buyoff':
        spoken = f"Credits speak louder than blasters, {pname}. Claim {item_lbl} and forget you saw me."
        bark, mood = "Pleasure doing business.", 'cautious'
    elif bk == 'escort_rally':
        spoken = f"Stay close, {pname} — keep hostiles off me until we reach extraction."
        bark, mood = "Keep moving!", 'desperate'
    elif bk == 'disputant_plea':
        claim = str(ex.get('side_claim') or '').strip()
        opp = str(ex.get('opposing_disputant') or 'the other party').strip()
        spoken = claim or f"Hear my grievance directly, {pname}: {opp}'s breach of charter must not stand."
        bark, mood = "Judge my claim fairly!", 'cautious'
    elif bk == 'suspect_confront':
        clues = list(ex.get('clues') or ())
        if ex.get('is_guilty') and clues:
            spoken = f"Watch your accusations, {pname}. Those logs prove nothing — keep quiet and we can make a deal."
            bark, mood = "Lower your voice!", 'conspiratorial'
        else:
            spoken = str(ex.get('alibi') or f"Check the logs again, {pname} — I had nothing to do with it.")
            bark, mood = "I stand by my alibi.", 'cautious'
    elif bk == 'suspect_alibi':
        spoken = str(ex.get('alibi') or f"Ask the dock sensors, {pname} — I wasn't near the body.")
        bark, mood = '', 'cautious'
    elif bk == 'hq_greeting':
        f_name = str(ex.get('faction_name') or 'our order')
        r_title = str(ex.get('rank_title') or 'Traveller')
        spoken = f"Welcome to {packet.get('zone_label') or f_name}, {pname}. Deeds—not idle boasts—earn standing with {f_name} ({r_title})."
        bark, mood = '', 'respectful'
    elif bk == 'quest_complete':
        res_m = str(ex.get('resolution_method') or ex.get('resolution') or 'standard')
        if res_m == 'false_accuse':
            spoken = f"You condemned the wrong spacer on '{title}', {pname} — the real killer slipped away."
            mood = 'hostile'
        elif res_m == 'bribe':
            spoken = f"So hush money settled '{title}', {pname}. Remember secrets have weight in this galaxy."
            mood = 'conspiratorial'
        elif res_m == 'persuaded':
            spoken = f"Impressive restraint settling '{title}' without bloodshed, {pname}. Take your earned cut."
            mood = 'warm'
        else:
            spoken = f"Clean finish on '{title}', {pname} — word of this will spread across {packet.get('planet') or 'the sector'}."
            mood = 'proud'
        bark = ''
    else:
        spoken = brief or f"{pname}, '{title}' needs handling in {packet.get('zone_label') or 'this sector'}."
        bark, mood = '', 'respectful'

    return dict(spoken=spoken, npc_bark=bark, mood=mood, source='fallback', model='offline', latency_ms=0)


def emit_voiced_quest_beat(daemon, packet: dict, voice_result: dict | None, *, npc_id: int = 0) -> dict:
    """Clean unscripted LLM dialogue, enforce wire limits, emit to game chat/bark, and record telemetry."""
    res = dict(voice_result or {})
    speaker = str(packet.get('speaker_name') or 'Contact')
    prefix = f"[{speaker}] "
    max_body_chars = max(48, CHAT_WIRE_MAX_CHARS - len(prefix))
    max_body_bytes = max(48, CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))

    fb = build_offline_beat_voice(packet)
    cleaned = _clean_spoken_dialogue(str(res.get('spoken') or ''), speaker)
    if not cleaned:
        cleaned = _clean_spoken_dialogue(fb['spoken'], speaker)
        source = 'fallback'
        model = 'offline'
    else:
        source = str(res.get('source') or 'fallback')
        model = str(res.get('model') or 'offline')
    spoken = _clip_chat(cleaned, max_body_chars, max_body_bytes)
    bark = _clip_chat(_clean_spoken_dialogue(str(res.get('npc_bark') or ''), speaker), 72, 84)
    mood = str(res.get('mood') or fb.get('mood') or 'cautious')
    latency_ms = _safe_int(res.get('latency_ms'), 0, minimum=0)

    wire_line = f"{prefix}{spoken}"
    if hasattr(daemon, '_say'):
        daemon._say(wire_line)
    clean_bark = ' '.join(str(bark or '').split())
    safe_npc_id = _safe_int(npc_id, 0, minimum=0)
    if clean_bark and safe_npc_id > 0 and hasattr(daemon, '_sandbox_op'):
        try:
            daemon._sandbox_op('npc_bark', safe_npc_id, -1, 0, '3.5', clean_bark)
        except RuntimeError:
            pass

    rec = dict(
        qid=str(packet.get('qid') or ''),
        archetype=str(packet.get('archetype') or ''),
        beat_kind=str(packet.get('beat_kind') or ''),
        speaker=speaker,
        speaker_role=str(packet.get('speaker_role') or ''),
        source=source,
        model=model,
        latency_ms=latency_ms,
        error=str(res.get('error') or '')[:160],
        spoken=spoken,
        npc_bark=bark,
        mood=mood,
        wire_line=wire_line,
        wire_chars=len(wire_line),
        wire_bytes=len(wire_line.encode('utf-8')),
        params=dict(
            planet=packet.get('planet'),
            zone_id=packet.get('zone_id'),
            title=packet.get('title'),
            target_name=packet.get('target_name'),
            required_item_label=packet.get('required_item_label'),
            stage_kind=packet.get('stage_kind'),
            resolution_method=packet.get('resolution_method'),
            extra=dict(packet.get('extra') or {}),
        ),
    )
    buf = getattr(daemon, '_last_voiced_beats', None)
    if not isinstance(buf, list):
        buf = []
        daemon._last_voiced_beats = buf
    buf.append(rec)
    if len(buf) > 48:
        del buf[:-48]

    pname = str((packet.get('player') or {}).get('name') or '').strip()
    from .mmo_server import admission
    if pname and hasattr(daemon, '_ensure_player') and not admission.service_blocked(daemon, pname):
        try:
            prec = daemon._ensure_player(pname, mark_dirty=True)
            ch = ensure_chronicle(prec)
            mem_bucket = list((ch.get('npc_memory') or {}).get(speaker, ()))
            mem_bucket.append(dq_mod._clip(f"{packet.get('beat_kind')}: {spoken[:68]}", 110))
            ch.setdefault('npc_memory', {})[speaker] = mem_bucket[-3:]
            if hasattr(daemon, '_dirty_players'):
                daemon._dirty_players.add(pname)
        except Exception:
            pass
    return rec
