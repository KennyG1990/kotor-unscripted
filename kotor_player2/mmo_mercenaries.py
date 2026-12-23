"""Hireable Cantina & Faction AI Mercenaries with Guild Wars 4-Slot Human-Priority Cap (`MERC-1`).

Zero-Joule deterministic companion system:
- Generic cantina mercenaries (no faction standing required) + Faction Specialists (`FACTION-1` >= 100 standing).
- Strict Guild Wars 1-style 4-slot cap: `Humans + Hired Mercenaries <= 4`.
  When a real human joins `!party accept` or Ops group size > 4, newest hired mercs step down automatically.
- Runs 100% on deterministic C++ combat/move/heal commands (`0 ms` LLM latency, `0` AI token cost).
"""
from __future__ import annotations


from dataclasses import dataclass
import math
from pathlib import Path
import re
import time

from . import budget as budget_mod, factions as factions_mod, force_bond, mmo_economy as econ, raid_storage, settings_page
from .mmo_server import admission

FORCE_CLASS_IDS: frozenset[int] = frozenset({3, 4, 5, 11, 12, 13, 14, 15, 16})


_ANSI_ESCAPE_RE = re.compile(r'\x1b\[[0-9;?]*[ -/]*[@-~]')
_CTRL_CHAR_RE = re.compile(r'[\x00-\x1f\x7f]')


def _strip_control_chars(raw) -> str:
    txt = str(raw or '')
    txt = _ANSI_ESCAPE_RE.sub('', txt)
    return _CTRL_CHAR_RE.sub(' ', txt)


MAX_GROUP_SLOTS = 4
DEFAULT_UPKEEP_INTERVAL_SEC = 3600.0
MERC_HOSTILE_DISTANCE_M = 16.0
MERC_FOLLOW_TELEPORT_M = 28.0
MERC_FOLLOW_WALK_M = 6.5
MERC_HEAL_COOLDOWN_SEC = 8.0
MEDIC_INTERFACE_COOLDOWN_SEC = 16.0
DROID_PROTOCOL_SLOTS = 2
REFLEX_PROTOCOL_FEAT_ID = 125
DROID_TEMPLATES: frozenset[str] = frozenset({
    'g_assaultdroid01',
    'g_assaultdroid02',
    'g_assaultdroid03',
    'g_wardroid01',
    'g_wardroid02',
    'p_t3m4',
    'c_drdastro',
    'c_drdmkone',
    'c_drdwar',
    'c_drdprot',
    'c_drdassassin',
})
DROID_LIEUTENANT_PRESETS: frozenset[str] = frozenset({'slicer'})
LIEUTENANT_TALK_COOLDOWN_SEC = 8.0
LIEUTENANT_BARK_COOLDOWN_SEC = 90.0

SIGNATURE_LIEUTENANT_PRESETS: dict[str, dict] = {
    'vanguard': {
        'preset': 'vanguard',
        'name': 'Commander Vex',
        'title': 'Republic Vanguard',
        'archetype': 'tank',
        'personality': 'Disciplined Old Republic vanguard officer; dry tactical humor, fiercely protective of the squad.',
        'fallback_talk': 'Perimeter holds, Captain. Keep your saber up and watch the flanks.',
        'fallback_boss': 'Heavy threat neutralized. Good discipline under fire, Captain.',
    },
    'sentinel': {
        'preset': 'sentinel',
        'name': 'Kira Solis',
        'title': 'Jedi Field Sentinel',
        'archetype': 'healer',
        'personality': 'Calm, observant Force healer who notices small details and anchors the team under fire.',
        'fallback_talk': 'Stay centered. I will watch your vitals while you press the advance.',
        'fallback_boss': 'The Force steadied our hands today. Take a breath before we move on.',
    },
    'corsair': {
        'preset': 'corsair',
        'name': 'Dax Ordo',
        'title': 'Mandalorian Marksman',
        'archetype': 'ranged',
        'personality': 'Honor-bound Mandalorian sharpshooter; blunt, competitive, respects bold tactics.',
        'fallback_talk': 'Rifle is sighted in and power cells are green. Point me at a tough target.',
        'fallback_boss': 'Now THAT was worth the bounty. Next fight, try leaving me a piece.',
    },
    'slicer': {
        'preset': 'slicer',
        'name': 'T3-V9',
        'title': 'Shadow Slicer',
        'archetype': 'melee',
        'tpl': 'g_assaultdroid01',
        'personality': 'Sharp reconnaissance specialist with understated wit and crisp battlefield readouts.',
        'fallback_talk': 'Comlink encryption is clean and motion sensors are green across this sector.',
        'fallback_boss': 'Hostile signature flatlined. Logging combat telemetry to your datapad.',
    },
}

_LT_NAME_RE = re.compile(r"^[A-Za-z0-9 _'-]{2,24}$")


@dataclass(frozen=True)
class MercenarySpec:
    key: str
    name: str
    role: str              # 'tank' | 'healer' | 'ranged' | 'melee'
    hire_cost: int
    upkeep_per_hr: int
    k1_tpl: str
    k2_tpl: str
    faction_id: str = ''
    min_rep: int = 0
    ai_profile: str = 'skirmisher'
    feats: tuple[int, ...] = (84,)
    spells: tuple[int, ...] = ()
    hp_mult: float = 1.0
    fp_pool: int = 0
    description: str = ''


MERC_ARCHETYPES: tuple[MercenarySpec, ...] = (
    # Generic Cantina Mercenaries (4 balanced roles, no standing gate)
    MercenarySpec(
        key='tank',
        name='Republic Heavy Trooper',
        role='tank',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_sithtroop01',
        k2_tpl='g_sithtroop01',
        ai_profile='skirmisher',
        feats=(84, 28),
        hp_mult=1.35,
        description='Frontline armor & threat puller',
    ),
    MercenarySpec(
        key='healer',
        name='Ithorian Field Medic',
        role='healer',
        hire_cost=350,
        upkeep_per_hr=70,
        k1_tpl='g_sithcomm01',
        k2_tpl='g_sithcomm01',
        ai_profile='force_adept',
        feats=(84,),
        spells=(28,),
        hp_mult=0.95,
        fp_pool=160,
        description='Periodic med-surge & party triage',
    ),
    MercenarySpec(
        key='ranged',
        name='Outer Rim Sharpshooter',
        role='ranged',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_assaultdroid01',
        k2_tpl='g_assaultdroid01',
        ai_profile='skirmisher',
        feats=(30, 31),
        hp_mult=1.0,
        description='Sustained blaster suppression',
    ),
    MercenarySpec(
        key='melee',
        name='Echani Duelist',
        role='melee',
        hire_cost=300,
        upkeep_per_hr=60,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        ai_profile='skirmisher',
        feats=(11, 84),
        hp_mult=1.10,
        description='Fast vibroblade/saber flanker',
    ),
    # Faction Specialist Mercenaries (`FACTION-1` standing >= 100 + rival conflict check)
    MercenarySpec(
        key='sith_acolyte',
        name='Sith Acolyte',
        role='melee',
        hire_cost=500,
        upkeep_per_hr=100,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        faction_id='sith_academy',
        min_rep=100,
        ai_profile='force_adept',
        feats=(28, 84),
        spells=(43,),
        hp_mult=1.20,
        fp_pool=200,
        description='Dark-side blade & Force shock specialist',
    ),
    MercenarySpec(
        key='jedi_sentinel',
        name='Jedi Sentinel',
        role='healer',
        hire_cost=500,
        upkeep_per_hr=100,
        k1_tpl='g_darkjedi01',
        k2_tpl='g_darkjedi01',
        faction_id='jedi_order',
        min_rep=100,
        ai_profile='force_adept',
        feats=(1, 84),
        spells=(28, 23),
        hp_mult=1.15,
        fp_pool=220,
        description='Enclave guardian with Force Heal & Push',
    ),
    MercenarySpec(
        key='mandalorian_vindicator',
        name='Mandalorian Vindicator',
        role='tank',
        hire_cost=550,
        upkeep_per_hr=110,
        k1_tpl='g_mandalor01',
        k2_tpl='g_sithtroop01',
        faction_id='mandalorians',
        min_rep=100,
        ai_profile='skirmisher',
        feats=(28, 84),
        hp_mult=1.45,
        description='Heavy beskar bruiser & boss taunt',
    ),
    MercenarySpec(
        key='czerka_heavy',
        name='Czerka Heavy Enforcer',
        role='ranged',
        hire_cost=450,
        upkeep_per_hr=90,
        k1_tpl='g_assaultdroid01',
        k2_tpl='g_assaultdroid01',
        faction_id='czerka_corp',
        min_rep=100,
        ai_profile='skirmisher',
        feats=(29, 30),
        hp_mult=1.15,
        description='Corporate heavy ordnance trooper',
    ),
)

MERC_BY_KEY: dict[str, MercenarySpec] = {m.key: m for m in MERC_ARCHETYPES}

MERC_ALIASES: dict[str, str] = {
    'heavy': 'tank',
    'trooper': 'tank',
    'medic': 'healer',
    'ithorian': 'healer',
    'dps': 'ranged',
    'sharpshooter': 'ranged',
    'sniper': 'ranged',
    'duelist': 'melee',
    'echani': 'melee',
    'sith': 'sith_acolyte',
    'acolyte': 'sith_acolyte',
    'jedi': 'jedi_sentinel',
    'sentinel': 'jedi_sentinel',
    'mando': 'mandalorian_vindicator',
    'mandalorian': 'mandalorian_vindicator',
    'vindicator': 'mandalorian_vindicator',
    'czerka': 'czerka_heavy',
}


def resolve_merc_spec(query: str) -> MercenarySpec | None:
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in MERC_BY_KEY:
        return MERC_BY_KEY[clean]
    if clean in MERC_ALIASES:
        return MERC_BY_KEY.get(MERC_ALIASES[clean])
    for spec in MERC_ARCHETYPES:
        if len(clean) >= 3 and (clean in spec.key or clean in spec.name.lower().replace(' ', '_')):
            return spec
    return None


def max_mercs_for_group(human_count: int) -> int:
    """Guild Wars 1-style human-priority cap: `Humans + AI <= 4`, `0` in Ops (> 4 humans)."""
    n = max(1, int(human_count or 1))
    return max(0, MAX_GROUP_SLOTS - n)


@dataclass(frozen=True)
class DroidProtocolSpec:
    key: str
    name: str
    category: str              # 'plating' | 'reflex' | 'medic'
    hire_cost: int
    ac_bonus: int = 0
    feat_id: int = 0
    requires_k2: bool = False
    grants_medic_pulse: bool = False
    summary: str = ''


DROID_PROTOCOLS: tuple[DroidProtocolSpec, ...] = (
    DroidProtocolSpec(
        key='dura_plating_1',
        name='Dura Plating Mk I',
        category='plating',
        hire_cost=100,
        ac_bonus=1,
        summary='Defense +1',
    ),
    DroidProtocolSpec(
        key='dura_plating_2',
        name='Dura Plating Mk II',
        category='plating',
        hire_cost=200,
        ac_bonus=2,
        summary='Defense +2',
    ),
    DroidProtocolSpec(
        key='dura_plating_3',
        name='Dura Plating Mk III',
        category='plating',
        hire_cost=350,
        ac_bonus=3,
        summary='Defense +3',
    ),
    DroidProtocolSpec(
        key='reflex_protocol',
        name='Reflex Protocol',
        category='reflex',
        hire_cost=250,
        feat_id=REFLEX_PROTOCOL_FEAT_ID,
        requires_k2=True,
        summary='Evasion feat (K2)',
    ),
    DroidProtocolSpec(
        key='medic_interface',
        name='Medic Interface',
        category='medic',
        hire_cost=200,
        grants_medic_pulse=True,
        summary='16s triage heal pulse',
    ),
)

DROID_PROTOCOL_BY_KEY: dict[str, DroidProtocolSpec] = {p.key: p for p in DROID_PROTOCOLS}

DROID_PROTOCOL_ALIASES: dict[str, str] = {
    'dura1': 'dura_plating_1',
    'mk1': 'dura_plating_1',
    'plating1': 'dura_plating_1',
    'dura_plating_mk_i': 'dura_plating_1',
    'dura2': 'dura_plating_2',
    'mk2': 'dura_plating_2',
    'plating2': 'dura_plating_2',
    'dura_plating_mk_ii': 'dura_plating_2',
    'dura3': 'dura_plating_3',
    'mk3': 'dura_plating_3',
    'plating3': 'dura_plating_3',
    'dura_plating_mk_iii': 'dura_plating_3',
    'reflex': 'reflex_protocol',
    'evasion': 'reflex_protocol',
    'medic': 'medic_interface',
    'med': 'medic_interface',
}


def resolve_droid_protocol(query: str) -> DroidProtocolSpec | None:
    clean = str(query or '').strip().lower().replace('-', '_').replace(' ', '_')
    if not clean:
        return None
    if clean in DROID_PROTOCOL_BY_KEY:
        return DROID_PROTOCOL_BY_KEY[clean]
    if clean in DROID_PROTOCOL_ALIASES:
        return DROID_PROTOCOL_BY_KEY.get(DROID_PROTOCOL_ALIASES[clean])
    for spec in DROID_PROTOCOLS:
        if spec.name.lower().replace('-', '_').replace(' ', '_') == clean:
            return spec
    return None


def has_k2_content(daemon) -> bool:
    """Return True when KotOR II feats/content (e.g. feat 125 Evasion) are loaded."""
    if daemon is None:
        return True
    mode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', '') or '').strip().lower()
    gid = str(getattr(getattr(daemon, 'zone', None), 'game_id', '') or '').strip().lower()
    return bool(mode in ('k2', 'combined') or gid == 'k2')


def is_force_merc(spec: MercenarySpec | None = None, *, ai_profile: str = '', fp_pool: int = 0) -> bool:
    """Return True when the mercenary or lieutenant uses the Force."""
    prof = str(spec.ai_profile if spec is not None else ai_profile or '').strip().lower()
    fp = int(spec.fp_pool if spec is not None else fp_pool or 0)
    return prof == 'force_adept' or fp > 0


def owner_is_force_user(daemon, owner: str, guest_entry: dict | None = None) -> bool:
    """Return True when the Persistent Galaxy player holds Force sensitivity or a Jedi/Sith class."""
    g_info = (guest_entry or {}).get('guest') or {}
    sheet = (guest_entry or {}).get('sheet') or {}
    cids: set[int] = set()
    for cid in (g_info.get('class_id'), sheet.get('class_id')):
        if isinstance(cid, int) and not isinstance(cid, bool):
            cids.add(cid)
    for cls_list in (g_info.get('classes') or (), sheet.get('classes') or ()):
        if not isinstance(cls_list, (list, tuple)):
            continue
        for entry in cls_list:
            if isinstance(entry, dict):
                val = entry.get('class')
                if val is None:
                    val = entry.get('id')
                if val is None:
                    val = entry.get('class_id')
                if isinstance(val, int) and not isinstance(val, bool):
                    cids.add(val)
            elif isinstance(entry, int) and not isinstance(entry, bool):
                cids.add(entry)
    if cids & FORCE_CLASS_IDS:
        return True
    if bool(g_info.get('forceUser')) or bool(sheet.get('forceUser')):
        return True
    if int(g_info.get('maxFp') or 0) > 0 or int(sheet.get('maxFp') or 0) > 0:
        return True
    prec = None
    if daemon is not None and hasattr(daemon, '_ensure_player'):
        try:
            prec = daemon._ensure_player(owner)
        except Exception:
            prec = None
    if isinstance(prec, dict):
        if prec.get('awakened') or prec.get('force_sensitive'):
            return True
        for key in ('class_id', 'jedi_class', 'advanced_class', 'prestige_class'):
            val = prec.get(key)
            if isinstance(val, int) and not isinstance(val, bool) and val in FORCE_CLASS_IDS:
                return True
            if isinstance(val, str) and ('jedi' in val.lower() or 'sith' in val.lower()):
                return True
    return False


def is_droid_merc(spec: MercenarySpec | None = None, *, tpl: str = '', preset_key: str = '') -> bool:
    if str(preset_key or '').strip().lower() in DROID_LIEUTENANT_PRESETS:
        return True
    if str(tpl or '').strip().lower() in DROID_TEMPLATES:
        return True
    if spec is not None:
        if spec.k1_tpl.strip().lower() in DROID_TEMPLATES or spec.k2_tpl.strip().lower() in DROID_TEMPLATES:
            return True
    return False


def droid_protocol_slots(spec: MercenarySpec | None = None, *, tpl: str = '', preset_key: str = '') -> int:
    return DROID_PROTOCOL_SLOTS if is_droid_merc(spec, tpl=tpl, preset_key=preset_key) else 0


def available_droid_protocols(daemon=None) -> tuple[DroidProtocolSpec, ...]:
    k2_ok = has_k2_content(daemon)
    return tuple(p for p in DROID_PROTOCOLS if k2_ok or not p.requires_k2)


def validate_droid_protocols(
    protocols,
    *,
    spec: MercenarySpec | None = None,
    tpl: str = '',
    preset_key: str = '',
    k2_available: bool = True,
) -> tuple[bool, str, tuple[DroidProtocolSpec, ...]]:
    items = tuple(protocols or ())
    if not items:
        return True, '', ()
    slots = droid_protocol_slots(spec, tpl=tpl, preset_key=preset_key)
    if slots <= 0:
        return False, '[DROID] Only droid mercenaries can fit droid protocols (max 2 slots).', ()

    resolved: list[DroidProtocolSpec] = []
    seen_keys: set[str] = set()
    plating_count = 0
    for raw in items:
        pspec = raw if isinstance(raw, DroidProtocolSpec) else resolve_droid_protocol(str(raw))
        if pspec is None:
            return False, f"[DROID] Unknown droid protocol '{raw}'.", ()
        if pspec.key in seen_keys:
            return False, f"[DROID] Duplicate protocol '{pspec.name}' is not allowed.", ()
        if pspec.requires_k2 and not k2_available:
            return False, f"[DROID] {pspec.name} requires KotOR II content (unavailable on KotOR I install).", ()
        if pspec.category == 'plating':
            plating_count += 1
            if plating_count > 1:
                return False, '[DROID] Only one Dura Plating protocol may be fitted per droid.', ()
        seen_keys.add(pspec.key)
        resolved.append(pspec)
        if len(resolved) > slots:
            return False, f'[DROID] Maximum {slots} protocols per droid contract exceeded.', ()
    return True, '', tuple(resolved)


def protocol_cost_and_upkeep(resolved: tuple[DroidProtocolSpec, ...] | list[DroidProtocolSpec]) -> tuple[int, int]:
    extra_hire = sum(int(p.hire_cost) for p in (resolved or ()))
    extra_upkeep = sum(int(round(int(p.hire_cost) * 0.10)) for p in (resolved or ()))
    return extra_hire, extra_upkeep


class MercenaryManager:
    """Manages per-player/per-party hired AI mercenaries and deterministic follow/combat/heal AI."""

    def __init__(self, *, upkeep_interval_sec: float = DEFAULT_UPKEEP_INTERVAL_SEC):
        self.upkeep_interval_sec = max(10.0, float(upkeep_interval_sec))
        self.active_mercs: dict[int, dict] = {}
        self._last_ai_step_at = 0.0
        self._budget: budget_mod.CallBudget | None = None
        self._budget_dir: Path | None = None
        self._talk_cd: dict[str, float] = {}
        self._bark_cd: dict[str, float] = {}
        self.llm_calls_submitted = 0
        self.llm_fallbacks = 0

    def get_budget(self, daemon) -> budget_mod.CallBudget:
        """Return isolated per-server `budget.CallBudget` enforcing PER_MINUTE=6 & DAILY_JOULES=200 (`MERC-2`)."""
        sdir = Path(getattr(daemon, 'server_dir', '.') or '.')
        if self._budget is None or self._budget_dir != sdir:
            self._budget_dir = sdir
            self._budget = budget_mod.CallBudget(
                per_minute=budget_mod.PER_MINUTE,
                daily=budget_mod.DAILY_JOULES,
                day_file=sdir / 'lieutenant-joules.json',
            )
        return self._budget

    def lieutenant_for_owner(self, owner: str) -> dict | None:
        olow = str(owner or '').strip().lower()
        for m in self.active_mercs.values():
            if m.get('is_lieutenant') and str(m.get('owner') or '').lower() == olow:
                return m
        return None

    @staticmethod
    def _clean_lt_preset(preset_key: str) -> str:
        clean = str(preset_key or '').strip().lower()
        return clean if clean in SIGNATURE_LIEUTENANT_PRESETS else 'vanguard'

    def get_or_init_lieutenant_profile(self, daemon, owner: str, preset_key: str = '') -> dict:
        if admission.service_blocked(daemon, owner):
            prec = (getattr(daemon, 'players', None) or {}).get(owner) or {}
            existing = prec.get('signature_lieutenant')
            if isinstance(existing, dict):
                prof = dict(existing)
                pk = self._clean_lt_preset(prof.get('preset') or 'vanguard')
            else:
                pk = self._clean_lt_preset(preset_key or 'vanguard')
                prof = {}
            base = SIGNATURE_LIEUTENANT_PRESETS[pk]
            prof.setdefault('preset', pk)
            prof.setdefault('name', base['name'])
            prof.setdefault('title', base['title'])
            prof.setdefault('archetype', base['archetype'])
            prof.setdefault('personality', base['personality'])
            prof.setdefault('talks', 0)
            prof.setdefault('barks', 0)
            return prof
        prec = daemon._ensure_player(owner, refresh_from_disk=True)
        prof = prec.get('signature_lieutenant')
        changed = False
        if not isinstance(prof, dict):
            pk = self._clean_lt_preset(preset_key or 'vanguard')
            base = SIGNATURE_LIEUTENANT_PRESETS[pk]
            prof = {
                'preset': pk,
                'name': base['name'],
                'title': base['title'],
                'archetype': base['archetype'],
                'personality': base['personality'],
                'talks': 0,
                'barks': 0,
            }
            prec['signature_lieutenant'] = prof
            changed = True
        elif preset_key and str(preset_key).strip().lower() in SIGNATURE_LIEUTENANT_PRESETS:
            pk = str(preset_key).strip().lower()
            if prof.get('preset') != pk:
                base = SIGNATURE_LIEUTENANT_PRESETS[pk]
                prof['preset'] = pk
                prof['name'] = base['name']
                prof['title'] = base['title']
                prof['archetype'] = base['archetype']
                prof['personality'] = base['personality']
                changed = True
        else:
            pk = self._clean_lt_preset(prof.get('preset') or 'vanguard')
            base = SIGNATURE_LIEUTENANT_PRESETS[pk]
            prof.setdefault('preset', pk)
            prof.setdefault('name', base['name'])
            prof.setdefault('title', base['title'])
            prof.setdefault('archetype', base['archetype'])
            prof.setdefault('personality', base['personality'])
            prof.setdefault('talks', 0)
            prof.setdefault('barks', 0)
        if changed:
            daemon._dirty_players.add(owner)
            daemon._save_players(names=[owner])
        return prof

    def summon_lieutenant(
        self,
        daemon,
        guest_entry: dict,
        owner: str,
        preset_arg: str = '',
        *,
        protocols=(),
        now: float | None = None,
    ) -> tuple[bool, str, dict | None]:
        """Summon opt-in Signature Lieutenant (<= 1 per player, shares 4-slot cap, deterministic C++ combat)."""
        if admission.service_blocked(daemon, owner):
            return (
                False,
                f"[LIEUTENANT] {owner}: hyperspace transit in progress - lieutenant unavailable until arrival.",
                None,
            )
        ts = float(time.monotonic() if now is None else now)
        existing = self.lieutenant_for_owner(owner)
        if existing is not None:
            return (
                False,
                f"[LIEUTENANT] {owner}: Signature Lieutenant {existing['name']} is already active (dismiss them first).",
                existing,
            )

        req_preset = str(preset_arg or '').strip().lower()
        if req_preset and req_preset not in SIGNATURE_LIEUTENANT_PRESETS:
            opts = ', '.join(sorted(SIGNATURE_LIEUTENANT_PRESETS))
            return False, f"[LIEUTENANT] Unknown preset '{preset_arg}'. Choose: {opts}.", None

        try:
            members, is_ops = self.group_members_for(daemon, owner, require_roster=True)
        except raid_storage.Unavailable:
            return False, "Raid roster unavailable. Retry after the group updates resume.", None
        if is_ops and len(members) >= MAX_GROUP_SLOTS:
            return False, f"[LIEUTENANT] {owner}: Signature Lieutenants cannot join Raid Ops groups (> 4 slots already).", None
        group_mercs = self.mercs_for_group(daemon, members)
        allowed = max_mercs_for_group(len(members))
        if len(group_mercs) >= allowed:
            return (
                False,
                f"[LIEUTENANT] Party 4-slot cap reached ({len(members)} humans + {len(group_mercs)} AI = {len(members) + len(group_mercs)}/4). "
                "Dismiss a mercenary first.",
                None,
            )

        prec_preview = daemon._ensure_player(owner, refresh_from_disk=True)
        existing_lt_prof = prec_preview.get('signature_lieutenant') if isinstance(prec_preview.get('signature_lieutenant'), dict) else {}
        target_preset = req_preset or self._clean_lt_preset(existing_lt_prof.get('preset') or 'vanguard')
        ok_proto, proto_err, resolved_protos = validate_droid_protocols(
            protocols,
            preset_key=target_preset,
            k2_available=has_k2_content(daemon),
        )
        if not ok_proto:
            return False, proto_err, None

        extra_hire, extra_upkeep = protocol_cost_and_upkeep(resolved_protos)
        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else owner
        if extra_hire > 0:
            wallet = self._credits_for(daemon, guest_entry, owner)
            if wallet < extra_hire:
                return False, f"[DROID] {owner}: need {extra_hire} cr for lieutenant protocols (have {wallet} cr).", None

        prof = self.get_or_init_lieutenant_profile(daemon, owner, preset_key=req_preset)
        spec = MERC_BY_KEY.get(prof['archetype']) or MERC_BY_KEY['tank']

        owner_pos = ((guest_entry or {}).get('guest') or {}).get('position') or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        offset_idx = len(self.mercs_for_owner(owner))
        ang = offset_idx * 1.4 + 0.5
        tx = float(owner_pos[0]) + math.cos(ang) * 2.2
        ty = float(owner_pos[1]) + math.sin(ang) * 2.2
        tz = float(owner_pos[2]) if len(owner_pos) >= 3 else 0.0

        preset_tpl = str(SIGNATURE_LIEUTENANT_PRESETS.get(prof['preset'], {}).get('tpl') or '').strip().lower()
        tpl = preset_tpl or self._template_for_epoch(daemon, spec)
        lvl = daemon._effective_level(guest_entry) if hasattr(daemon, '_effective_level') else 4
        hp_val = max(100, int(round((85 + lvl * 28) * spec.hp_mult)))

        if extra_hire > 0:
            try:
                daemon._sandbox_op('grant', tref, 0, -extra_hire, '-')
            except RuntimeError as err:
                return False, f"[DROID] Credit charge failed for lieutenant protocols: {err}", None

        all_feats = list(spec.feats)
        for pspec in resolved_protos:
            if pspec.feat_id > 0 and pspec.feat_id not in all_feats:
                all_feats.append(pspec.feat_id)
        ac_bonus = max((int(p.ac_bonus) for p in resolved_protos), default=0)
        has_medic = any(p.grants_medic_pulse for p in resolved_protos)

        try:
            sp_res = daemon._sandbox_op('spawn', tpl, f'{tx:.2f}', f'{ty:.2f}', f'{tz:.2f}', 2, hp_val)
            mid = int((sp_res or {}).get('id') or 0)
            if mid <= 0:
                raise RuntimeError('invalid spawned creature id')
            daemon._sandbox_op('set_faction', mid, 2)
            spells_arg = ','.join(str(s) for s in spec.spells) if spec.spells else '-'
            feats_arg = ','.join(str(f) for f in all_feats) if all_feats else '-'
            if ac_bonus > 0:
                daemon._sandbox_op('tune_npc', mid, hp_val, spec.fp_pool, spec.ai_profile, spells_arg, feats_arg, lvl, '-', '-', ac_bonus)
            else:
                daemon._sandbox_op('tune_npc', mid, hp_val, spec.fp_pool, spec.ai_profile, spells_arg, feats_arg, lvl, '-')
            try:
                daemon._sandbox_op('interact_register', mid, f'merc_{owner}_{mid}')
            except RuntimeError:
                pass
        except RuntimeError as err:
            if extra_hire > 0:
                try:
                    daemon._sandbox_op('grant', tref, 0, extra_hire, '-')
                except RuntimeError:
                    pass
            return False, f"[LIEUTENANT] Unable to summon {prof['name']}: {err}", None

        rec = dict(
            id=mid,
            owner=owner,
            key=spec.key,
            name=str(prof['name']),
            title=str(prof.get('title') or 'Signature Lieutenant'),
            role=spec.role,
            tpl=tpl,
            hp=hp_val,
            maxhp=hp_val,
            upkeep=extra_upkeep,
            is_lieutenant=True,
            persona_key=str(prof['preset']),
            personality=str(prof['personality']),
            protocols=[p.key for p in resolved_protos],
            protocol_names=[p.name for p in resolved_protos],
            ac_bonus=ac_bonus,
            has_medic_interface=has_medic,
            hired_at=ts,
            next_upkeep_at=ts + self.upkeep_interval_sec,
            next_heal_at=0.0,
            pos=[float(sp_res.get('x', tx)), float(sp_res.get('y', ty)), float(sp_res.get('z', tz))],
        )
        self.active_mercs[mid] = rec

        bond_note = self._attach_force_bond_if_eligible(
            daemon, guest_entry, owner, spec, rec, mid, is_lieutenant=True, ts=ts
        )

        members_after, _ = self.group_members_for(daemon, owner)
        used = len(members_after) + len(self.mercs_for_group(daemon, members_after))
        proto_note = f" [Fitted: {', '.join(rec['protocol_names'])}]" if rec['protocol_names'] else ''
        return (
            True,
            f"[LIEUTENANT] {rec['name']} ({rec['title']}, {rec['role'].title()}, {hp_val} HP) joined {owner} "
            f"[{extra_upkeep} cr/hr, budget-guarded AI]{proto_note}{bond_note} ({used}/{MAX_GROUP_SLOTS} party slots).",
            rec,
        )

    def dismiss_lieutenant(self, daemon, owner: str) -> tuple[bool, str]:
        if admission.service_blocked(daemon, owner):
            return False, f"[LIEUTENANT] {owner}: hyperspace transit in progress - lieutenant unavailable until arrival."
        lt = self.lieutenant_for_owner(owner)
        if lt is None:
            return False, f"[LIEUTENANT] {owner}: you have no active Signature Lieutenant summoned."
        self._remove_merc_object(daemon, int(lt['id']))
        return True, f"[LIEUTENANT] {owner} dismissed {lt['name']} back to quarters."

    def customize_lieutenant(
        self,
        daemon,
        owner: str,
        *,
        personality: str | None = None,
        name: str | None = None,
    ) -> tuple[bool, str]:
        if admission.service_blocked(daemon, owner):
            return False, f"[LIEUTENANT] {owner}: hyperspace transit in progress - lieutenant unavailable until arrival."
        prof = self.get_or_init_lieutenant_profile(daemon, owner)
        changed = []
        if name is not None:
            clean_name = ' '.join(str(name).split()).strip()
            if not _LT_NAME_RE.fullmatch(clean_name):
                return False, f"[LIEUTENANT] {owner}: name must be 2-24 safe characters (letters, digits, spaces, _ or -)."
            prof['name'] = clean_name
            changed.append(f"name='{clean_name}'")
        if personality is not None:
            clean_p = ' '.join(_strip_control_chars(personality).split()).strip()
            if len(clean_p) < 4 or len(clean_p) > 160:
                return False, f"[LIEUTENANT] {owner}: personality bio must be 4-160 characters."
            prof['personality'] = clean_p
            changed.append('personality updated')
        if not changed:
            return False, f"[LIEUTENANT] {owner}: provide a name or personality description."

        daemon._dirty_players.add(owner)
        daemon._save_players(names=[owner])
        active = self.lieutenant_for_owner(owner)
        if active is not None:
            active['name'] = str(prof['name'])
            active['personality'] = str(prof['personality'])
        return True, f"[LIEUTENANT] {owner}: Signature Lieutenant {prof['name']} ({', '.join(changed)})."

    def _deterministic_fallback_line(self, rec: dict, trigger: str, context: str = '') -> str:
        pkey = self._clean_lt_preset(rec.get('persona_key') or 'vanguard')
        preset = SIGNATURE_LIEUTENANT_PRESETS[pkey]
        if trigger == 'boss_slain':
            return str(preset['fallback_boss'])
        if context:
            return f"Copy that. {preset['fallback_talk']}"
        return str(preset['fallback_talk'])

    def _nonblocking_budget_take(self, call_budget: budget_mod.CallBudget, kind: str, who: str) -> float:
        """Acquire a CallBudget slot immediately without blocking the server tick for 30s when capped."""
        with call_budget.lock:
            now = call_budget.clock()
            call_budget._forget_old(now)
            limit = call_budget.minute_limit(now)
            if len(call_budget.calls) >= limit:
                call_budget._count(who, 'refused')
                raise budget_mod.OverBudget(
                    f'Call limit reached ({limit} a minute for all companions); {kind} was not made.',
                    minute=True,
                )
        return call_budget.take(kind, who=who)

    def _dispatch_lieutenant_llm(
        self,
        daemon,
        guest_entry: dict,
        owner: str,
        rec: dict,
        *,
        kind: str,
        user_prompt: str,
        trigger: str,
        now: float,
    ) -> tuple[bool, str]:
        fallback_line = self._deterministic_fallback_line(rec, trigger, user_prompt)
        call_budget = self.get_budget(daemon)
        lt_name = str(rec.get('name') or 'Lieutenant')
        lt_title = str(rec.get('title') or 'Signature Lieutenant')
        lt_persona = str(rec.get('personality') or '')
        lt_id = int(rec['id'])

        try:
            stamp = self._nonblocking_budget_take(call_budget, kind, lt_name)
        except budget_mod.OverBudget:
            self.llm_fallbacks += 1
            daemon._say_to_player(owner, guest_entry, f"[LT] {lt_name}: {fallback_line}")
            return True, 'fallback_over_budget'

        router = getattr(daemon, 'ai_router', None)
        has_live = (
            router is not None
            and callable(getattr(router, 'has_live_backend', None))
            and router.has_live_backend()
            and callable(getattr(router, 'submit_async', None))
        )
        if not has_live:
            call_budget.give_back(stamp, who=lt_name)
            self.llm_fallbacks += 1
            daemon._say_to_player(owner, guest_entry, f"[LT] {lt_name}: {fallback_line}")
            return True, 'fallback_offline'

        cap_stamp = None
        if callable(getattr(router, '_reserve_llm_call', None)):
            allowed_hourly, _, cap_stamp = router._reserve_llm_call('npc', now=now)
        else:
            allowed_hourly, _ = router.allow_llm_call('npc', now=now)
        if not allowed_hourly:
            call_budget.give_back(stamp, who=lt_name)
            self.llm_fallbacks += 1
            daemon._say_to_player(owner, guest_entry, f"[LT] {lt_name}: {fallback_line}")
            return True, 'fallback_hourly_cap'

        zone_lbl = getattr(getattr(daemon, 'zone', None), 'label', 'the frontier') or 'the frontier'
        schema = {
            'type': 'object',
            'additionalProperties': False,
            'properties': {
                'reply': {'type': 'string', 'minLength': 4, 'maxLength': 180},
            },
            'required': ['reply'],
        }
        sys_msg = (
            f"You are {lt_name} ({lt_title}), an Old Republic Signature Lieutenant serving {owner} in {zone_lbl}. "
            f"Personality: {lt_persona} "
            f"Reply strictly in JSON with a crisp in-character 1-sentence response (under 180 chars). "
            f"Never break character or claim items/credits/XP were granted."
        )
        messages = [
            {'role': 'system', 'content': sys_msg},
            {'role': 'user', 'content': str(user_prompt or 'Report status.')[:180]},
        ]

        def _worker() -> tuple[str, bool]:
            try:
                out, _, _ = router._call_structured(
                    messages,
                    'signature_lieutenant',
                    schema,
                    lambda v: ' '.join(str(v['reply']).split())[:180],
                    max_tokens=110,
                    wait=8,
                    cap_kind='npc',
                    cap_prechecked=True,
                    budgeted=False,
                )
                clean = str(out or '').strip()
                if clean:
                    return (clean, True)
            except Exception as err:
                if cap_stamp is not None and callable(getattr(router, '_maybe_refund_on_error', None)):
                    router._maybe_refund_on_error('npc', cap_stamp, err)
            call_budget.give_back(stamp, who=lt_name)
            if callable(getattr(router, 'record_fallback', None)):
                router.record_fallback('npc', 'lieutenant_error')
            return (fallback_line, False)

        def _on_done(payload) -> None:
            if lt_id not in self.active_mercs:
                return
            if isinstance(payload, tuple) and len(payload) == 2:
                text_out, was_live = str(payload[0]), bool(payload[1])
            elif isinstance(payload, str) and payload.strip():
                text_out, was_live = payload.strip(), False
            else:
                text_out, was_live = fallback_line, False
            if not was_live:
                self.llm_fallbacks += 1
            live_guest = (
                daemon._find_guest_by_name(daemon._latest_clients(), owner)
                if hasattr(daemon, '_find_guest_by_name') and hasattr(daemon, '_latest_clients')
                else None
            ) or guest_entry
            daemon._say_to_player(owner, live_guest, f"[LT] {lt_name}: {text_out}")

        queued, _q_reason = router.submit_async(
            owner,
            kind,
            _worker,
            _on_done,
            fallback=(fallback_line, False),
            timeout_sec=10.0,
            bypass_cooldown=True,
        )
        if not queued:
            call_budget.give_back(stamp, who=lt_name)
            if cap_stamp is not None and callable(getattr(router, 'refund_llm_call', None)):
                router.refund_llm_call('npc', cap_stamp)
            self.llm_fallbacks += 1
            daemon._say_to_player(owner, guest_entry, f"[LT] {lt_name}: {fallback_line}")
            return True, 'fallback_queue_busy'

        self.llm_calls_submitted += 1
        return True, 'queued'

    def talk_to_lieutenant(
        self,
        daemon,
        guest_entry: dict,
        owner: str,
        message: str = '',
        *,
        now: float | None = None,
    ) -> tuple[bool, str]:
        if admission.service_blocked(daemon, owner):
            return False, f"[LIEUTENANT] {owner}: hyperspace transit in progress - lieutenant unavailable until arrival."
        ts = float(time.monotonic() if now is None else now)
        rec = self.lieutenant_for_owner(owner)
        if rec is None:
            msg = f"[LIEUTENANT] {owner}: no active Signature Lieutenant summoned. Summon one from the Comlink."
            daemon._say_to_player(owner, guest_entry, msg)
            return False, msg
        okey = str(owner or '').strip().lower()
        ready_at = float(self._talk_cd.get(okey) or 0.0)
        if ts < ready_at:
            wait_s = max(1, int(math.ceil(ready_at - ts)))
            msg = f"[LIEUTENANT] {rec['name']}: give me a moment ({wait_s}s cooldown)."
            daemon._say_to_player(owner, guest_entry, msg)
            return False, msg
        self._talk_cd[okey] = ts + LIEUTENANT_TALK_COOLDOWN_SEC
        prec = daemon._ensure_player(owner)
        prof = prec.get('signature_lieutenant')
        if isinstance(prof, dict):
            prof['talks'] = int(prof.get('talks') or 0) + 1
            daemon._dirty_players.add(owner)
        speech = ' '.join(str(message or '').split())[:180] or 'Status check and tactical thoughts?'
        return self._dispatch_lieutenant_llm(
            daemon,
            guest_entry,
            owner,
            rec,
            kind='lieutenant_talk',
            user_prompt=f"{owner} says: {speech}",
            trigger='talk',
            now=ts,
        )

    def on_boss_slain(
        self,
        daemon,
        boss_name: str,
        raid_heroes: list[dict],
        *,
        now: float | None = None,
    ) -> int:
        ts = float(time.monotonic() if now is None else now)
        triggered = 0
        for hc in (raid_heroes or ()):
            owner = str((hc.get('guest') or {}).get('name') or hc.get('name') or '').strip()
            if not owner or admission.service_blocked(daemon, owner):
                continue
            rec = self.lieutenant_for_owner(owner)
            if rec is None:
                continue
            okey = owner.lower()
            if ts < float(self._bark_cd.get(okey) or 0.0):
                continue
            self._bark_cd[okey] = ts + LIEUTENANT_BARK_COOLDOWN_SEC
            prec = daemon._ensure_player(owner)
            prof = prec.get('signature_lieutenant')
            if isinstance(prof, dict):
                prof['barks'] = int(prof.get('barks') or 0) + 1
                daemon._dirty_players.add(owner)
            self._dispatch_lieutenant_llm(
                daemon,
                hc,
                owner,
                rec,
                kind='lieutenant_bark',
                user_prompt=f"Our squad just defeated World Boss {boss_name}. Give a short post-fight battle bark.",
                trigger='boss_slain',
                now=ts,
            )
            triggered += 1
        return triggered

    def format_lieutenant_status(self, daemon, owner: str) -> str:
        prof = self.get_or_init_lieutenant_profile(daemon, owner)
        active = self.lieutenant_for_owner(owner)
        snap = self.get_budget(daemon).snapshot()
        spent = snap.get('spent_today') or 0.0
        daily = snap.get('daily') or budget_mod.DAILY_JOULES
        state = f"ACTIVE ({active['hp']}/{active['maxhp']} HP)" if active else 'QUARTERS (Dismissed)'
        return (
            f"[LIEUTENANT] {prof['name']} [{prof['preset']}] | {state} | "
            f"Budget: {spent:g}/{daily:g}J ({snap.get('last_minute', 0)}/{snap.get('minute_limit', budget_mod.PER_MINUTE)} calls/min) | "
            f"Persona: {prof['personality']}"
        )

    def group_members_for(self, daemon, owner: str, *, require_roster=False) -> tuple[list[str], bool]:
        """Return `(human_member_names, is_ops)` for `owner`'s party or Ops group."""
        ops_mgr = getattr(daemon, 'ops_mgr', None)
        if ops_mgr is not None:
            lookup = getattr(ops_mgr, 'checked_ops_of', ops_mgr.ops_of) if require_roster else ops_mgr.ops_of
            ops = lookup(owner)
            if ops is not None:
                members = list(ops_mgr.members_of(ops))
                if owner not in members:
                    members.insert(0, owner)
                return members, True
        party = daemon._party_of(owner) if hasattr(daemon, '_party_of') else None
        if party and party.get('members'):
            members = list(party['members'])
            if owner not in members:
                members.insert(0, owner)
            return members, False
        return [owner], False

    def mercs_for_owner(self, owner: str) -> list[dict]:
        olow = str(owner or '').strip().lower()
        return sorted(
            [m for m in self.active_mercs.values() if str(m.get('owner') or '').lower() == olow],
            key=lambda r: float(r.get('hired_at') or 0.0),
        )

    def mercs_for_group(self, daemon, members: list[str]) -> list[dict]:
        mlow = {str(n or '').strip().lower() for n in (members or ()) if n}
        return sorted(
            [m for m in self.active_mercs.values() if str(m.get('owner') or '').lower() in mlow],
            key=lambda r: float(r.get('hired_at') or 0.0),
        )

    def _template_for_epoch(self, daemon, spec: MercenarySpec) -> str:
        epoch = 'k2' if (getattr(getattr(daemon, 'zone', None), 'game_id', '') == 'k2' or getattr(getattr(daemon, 'config', None), 'galaxy_mode', '') == 'k2') else 'k1'
        return spec.k2_tpl if epoch == 'k2' else spec.k1_tpl

    @staticmethod
    def _credits_for(daemon, guest_entry: dict, pname: str) -> int:
        try:
            credits, _ = econ.inspect_inventory(daemon, guest_entry, pname)
            return int(credits)
        except RuntimeError:
            return int(((guest_entry or {}).get('guest') or {}).get('credits') or 0)

    def check_eligibility(
        self,
        daemon,
        guest_entry: dict,
        owner: str,
        spec: MercenarySpec,
        *,
        extra_hire_cost: int = 0,
    ) -> tuple[bool, str]:
        if admission.service_blocked(daemon, owner):
            return False, f"[MERC] {owner}: hyperspace transit in progress - mercenaries unavailable until arrival."
        prec = daemon._ensure_player(owner, refresh_from_disk=True)
        try:
            members, is_ops = self.group_members_for(daemon, owner, require_roster=True)
        except raid_storage.Unavailable:
            return False, "Raid roster unavailable. Retry after the group updates resume."
        if is_ops and len(members) >= MAX_GROUP_SLOTS:
            return False, f"{owner}: Mercenaries cannot join Raid Ops groups (> 4 slots already)."
        human_count = len(members)
        group_mercs = self.mercs_for_group(daemon, members)
        allowed = max_mercs_for_group(human_count)
        if len(group_mercs) >= allowed:
            return (
                False,
                f"[MERC] Party 4-slot cap reached ({human_count} humans + {len(group_mercs)} mercs = {human_count + len(group_mercs)}/4). "
                "Dismiss a mercenary first or form a smaller group.",
            )
        if spec.faction_id:
            rep_map = prec.get('reputation') or {}
            rep_val = int(rep_map.get(spec.faction_id, 0))
            fspec = factions_mod.FACTION_BY_ID.get(spec.faction_id)
            fname = fspec.name if fspec else spec.faction_id
            for aff_fid in (prec.get('affiliations') or ()):
                if factions_mod.are_factions_rival(aff_fid, spec.faction_id):
                    aff_name = (factions_mod.FACTION_BY_ID.get(aff_fid) or fspec)
                    return False, f"[MERC] {spec.name} refuses service to rival {aff_name.name if aff_name else aff_fid} members."
            if rep_val < spec.min_rep:
                return False, f"[MERC] {spec.name} requires {spec.min_rep}+ standing with {fname} (currently {rep_val})."
        total_cost = int(spec.hire_cost) + max(0, int(extra_hire_cost or 0))
        wallet = self._credits_for(daemon, guest_entry, owner)
        if wallet < total_cost:
            return False, f"[MERC] {owner}: need {total_cost} cr to contract {spec.name} (have {wallet} cr)."
        return True, ''

    def hire_merc(
        self,
        daemon,
        guest_entry: dict,
        owner: str,
        query: str,
        *,
        protocols=(),
        now: float | None = None,
    ) -> tuple[bool, str, dict | None]:
        if admission.service_blocked(daemon, owner):
            return (
                False,
                f"[MERC] {owner}: hyperspace transit in progress - mercenaries unavailable until arrival.",
                None,
            )
        ts = float(time.monotonic() if now is None else now)
        spec = resolve_merc_spec(query)
        if spec is None:
            valid = ', '.join(m.key for m in MERC_ARCHETYPES)
            return False, f"[MERC] Unknown archetype '{query}'. Choose: {valid}.", None

        tpl = self._template_for_epoch(daemon, spec)
        ok_proto, proto_err, resolved_protos = validate_droid_protocols(
            protocols,
            spec=spec,
            tpl=tpl,
            k2_available=has_k2_content(daemon),
        )
        if not ok_proto:
            return False, proto_err, None

        extra_hire, extra_upkeep = protocol_cost_and_upkeep(resolved_protos)
        ok_elig, reason = self.check_eligibility(daemon, guest_entry, owner, spec, extra_hire_cost=extra_hire)
        if not ok_elig:
            return False, reason, None

        cid = (guest_entry or {}).get('id')
        tref = str(int(cid)) if cid is not None else owner
        owner_pos = ((guest_entry or {}).get('guest') or {}).get('position') or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        offset_idx = len(self.mercs_for_owner(owner))
        ang = offset_idx * 1.4
        tx = float(owner_pos[0]) + math.cos(ang) * 2.4
        ty = float(owner_pos[1]) + math.sin(ang) * 2.4
        tz = float(owner_pos[2]) if len(owner_pos) >= 3 else 0.0

        lvl = daemon._effective_level(guest_entry) if hasattr(daemon, '_effective_level') else 4
        hp_val = max(90, int(round((75 + lvl * 28) * spec.hp_mult)))
        total_cost = int(spec.hire_cost) + extra_hire
        total_upkeep = int(spec.upkeep_per_hr) + extra_upkeep

        all_feats = list(spec.feats)
        for pspec in resolved_protos:
            if pspec.feat_id > 0 and pspec.feat_id not in all_feats:
                all_feats.append(pspec.feat_id)
        ac_bonus = max((int(p.ac_bonus) for p in resolved_protos), default=0)
        has_medic = any(p.grants_medic_pulse for p in resolved_protos)

        try:
            daemon._sandbox_op('grant', tref, 0, -total_cost, '-')
        except RuntimeError as err:
            return False, f"[MERC] Credit charge failed for {spec.name}: {err}", None

        try:
            sp_res = daemon._sandbox_op('spawn', tpl, f'{tx:.2f}', f'{ty:.2f}', f'{tz:.2f}', 2, hp_val)
            mid = int((sp_res or {}).get('id') or 0)
            if mid <= 0:
                raise RuntimeError('invalid spawned creature id')
            daemon._sandbox_op('set_faction', mid, 2)
            spells_arg = ','.join(str(s) for s in spec.spells) if spec.spells else '-'
            feats_arg = ','.join(str(f) for f in all_feats) if all_feats else '-'
            if ac_bonus > 0:
                daemon._sandbox_op('tune_npc', mid, hp_val, spec.fp_pool, spec.ai_profile, spells_arg, feats_arg, lvl, '-', '-', ac_bonus)
            else:
                daemon._sandbox_op('tune_npc', mid, hp_val, spec.fp_pool, spec.ai_profile, spells_arg, feats_arg, lvl, '-')
            try:
                daemon._sandbox_op('interact_register', mid, f'merc_{owner}_{mid}')
            except RuntimeError:
                pass
        except RuntimeError as err:
            # Refund hire cost cleanly on spawn failure
            try:
                daemon._sandbox_op('grant', tref, 0, total_cost, '-')
            except RuntimeError:
                pass
            return False, f"[MERC] Unable to deploy {spec.name}: {err}", None

        rec = dict(
            id=mid,
            owner=owner,
            key=spec.key,
            name=spec.name,
            role=spec.role,
            tpl=tpl,
            hp=hp_val,
            maxhp=hp_val,
            upkeep=total_upkeep,
            protocols=[p.key for p in resolved_protos],
            protocol_names=[p.name for p in resolved_protos],
            ac_bonus=ac_bonus,
            has_medic_interface=has_medic,
            hired_at=ts,
            next_upkeep_at=ts + self.upkeep_interval_sec,
            next_heal_at=0.0,
            pos=[float(sp_res.get('x', tx)), float(sp_res.get('y', ty)), float(sp_res.get('z', tz))],
        )
        self.active_mercs[mid] = rec

        prec = daemon._ensure_player(owner, mark_dirty=True)
        prec['mercs_hired_total'] = int(prec.get('mercs_hired_total') or 0) + 1
        if hasattr(daemon, 'bounty_mgr') and daemon.bounty_mgr is not None:
            daemon.bounty_mgr.evaluate_title_unlocks(prec)
        daemon._save_players(names=[owner])

        bond_note = self._attach_force_bond_if_eligible(
            daemon, guest_entry, owner, spec, rec, mid, is_lieutenant=False, ts=ts
        )

        members, _ = self.group_members_for(daemon, owner)
        used = len(members) + len(self.mercs_for_group(daemon, members))
        proto_note = f" [Fitted: {', '.join(rec['protocol_names'])}]" if rec['protocol_names'] else ''
        msg = (
            f"[MERC HIRED] {spec.name} ({spec.role.title()}, {hp_val} HP){proto_note}{bond_note} joined {owner} "
            f"[-{total_cost} cr, {total_upkeep} cr/hr] ({used}/{MAX_GROUP_SLOTS} party slots)."
        )
        return True, msg, rec

    def _owner_bonded_merc(self, owner: str, *, exclude_mid: int = 0) -> dict | None:
        low = str(owner or '').strip().lower()
        for r in self.active_mercs.values():
            if int(r.get('id') or 0) == int(exclude_mid):
                continue
            if str(r.get('owner') or '').strip().lower() == low and int(r.get('force_bond_tier') or 0) > 0:
                return r
        return None

    def _attach_force_bond_if_eligible(
        self,
        daemon,
        guest_entry: dict | None,
        owner: str,
        spec: MercenarySpec,
        rec: dict,
        mid: int,
        *,
        is_lieutenant: bool,
        ts: float,
    ) -> str:
        if not is_force_merc(spec) or not owner_is_force_user(daemon, owner, guest_entry):
            return ''
        if self._owner_bonded_merc(owner, exclude_mid=mid) is not None:
            return ''
        key_part = str(rec.get('persona_key') or spec.key if is_lieutenant else spec.key).strip().lower()
        bond_key = f"{'lt' if is_lieutenant else 'merc'}:{key_part}"
        prec = daemon._ensure_player(owner, mark_dirty=True)
        bonds = prec.setdefault('hired_force_bonds', {})
        st = force_bond.clean_state(bonds.get(bond_key), max_tier=force_bond.HIRED_COMPANION_MAX_TIER)
        if st['status'] != 'active':
            st = force_bond.form_bond(st, willing=True)
        tier = max(1, min(force_bond.HIRED_COMPANION_MAX_TIER, int(st['tier'])))
        bonds[bond_key] = st
        daemon._dirty_players.add(owner)
        daemon._save_players(names=[owner])

        owner_gid = int(((guest_entry or {}).get('guest') or {}).get('id') or 0)
        bound_gid = 0
        if owner_gid > 0:
            try:
                daemon._sandbox_op('bond', owner_gid, int(mid), tier)
                bound_gid = owner_gid
            except RuntimeError:
                pass
        rec['force_bond_key'] = bond_key
        rec['force_bond_tier'] = tier
        rec['force_bond_owner_gid'] = bound_gid
        rec['last_bond_tick_at'] = float(ts)
        return f' [Force-Bond Tier {tier}]'

    def _remove_merc_object(self, daemon, mid: int) -> None:
        rec = self.active_mercs.pop(int(mid), None)
        if isinstance(rec, dict) and int(rec.get('force_bond_owner_gid') or 0) > 0 and int(rec.get('force_bond_tier') or 0) > 0:
            try:
                daemon._sandbox_op('bond', int(rec['force_bond_owner_gid']), int(mid), 0)
            except RuntimeError:
                pass
        try:
            daemon._sandbox_op('remove_object', int(mid))
        except RuntimeError:
            pass

    def dismiss_for_owner(self, daemon, owner: str, target: str = 'all', *, force: bool = False) -> tuple[int, str]:
        if not force and admission.service_blocked(daemon, owner):
            return 0, f"[MERC] {owner}: hyperspace transit in progress - mercenaries unavailable until arrival."
        owned = self.mercs_for_owner(owner)
        if not owned:
            return 0, f"[MERC] {owner}: you have no active hired mercenaries."
        tq = str(target or 'all').strip().lower()
        selected: list[dict] = []
        if not tq or tq in ('all', '*'):
            selected = owned
        elif tq.isdigit():
            idx = int(tq) - 1
            if 0 <= idx < len(owned):
                selected = [owned[idx]]
            else:
                selected = [m for m in owned if int(m['id']) == int(tq)]
        else:
            selected = [
                m for m in owned
                if tq in str(m.get('key') or '').lower() or tq in str(m.get('name') or '').lower()
            ]
        if not selected:
            return 0, f"[MERC] {owner}: no hired mercenary matching '{target}'."
        names = [m['name'] for m in selected]
        for m in selected:
            self._remove_merc_object(daemon, int(m['id']))
        return len(selected), f"[MERC DISMISSED] {owner} dismissed {', '.join(names)}."

    def despawn_all(self, daemon) -> int:
        ids = list(self.active_mercs.keys())
        for mid in ids:
            self._remove_merc_object(daemon, mid)
        return len(ids)

    def enforce_party_cap(self, daemon, members: list[str], *, reason: str = 'player joined') -> list[dict]:
        """Enforce Guild Wars 4-slot Human-Priority cap by evicting newest generic mercs before Lieutenants."""
        human_count = len(members or ())
        allowed = 0 if human_count > MAX_GROUP_SLOTS else max_mercs_for_group(human_count)
        group_mercs = sorted(
            self.mercs_for_group(daemon, members),
            key=lambda r: (0 if r.get('is_lieutenant') else 1, float(r.get('hired_at') or 0.0)),
        )
        evicted: list[dict] = []
        while len(group_mercs) > allowed:
            newest = group_mercs.pop()
            self._remove_merc_object(daemon, int(newest['id']))
            evicted.append(newest)
            if hasattr(daemon, '_say'):
                if newest.get('is_lieutenant'):
                    daemon._say(
                        f"[LIEUTENANT] {newest['name']} (serving {newest['owner']}) returned to quarters ({reason}; 4-slot cap)."
                    )
                else:
                    daemon._say(
                        f"[MERC] {newest['name']} (hired by {newest['owner']}) stepped down ({reason}; 4-slot cap)."
                    )
        return evicted

    def _find_nearest_hostile(self, by_id: dict, mpos: list[float], party_gids: set[int]) -> tuple[int | None, dict | None]:
        best_score = (99, MERC_HOSTILE_DISTANCE_M + 0.01)
        best_pair: tuple[int | None, dict | None] = (None, None)
        for oid, obj in (by_id or {}).items():
            if not isinstance(obj, dict) or obj.get('type') != 'creature' or obj.get('dead'):
                continue
            oid_int = int(oid)
            if oid_int in party_gids or oid_int in self.active_mercs:
                continue
            if not (obj.get('hostile') or obj.get('faction') == 1):
                continue
            opos = obj.get('pos')
            if not (isinstance(opos, (list, tuple)) and len(opos) >= 2):
                continue
            d = math.dist(mpos[:2], opos[:2])
            if d > MERC_HOSTILE_DISTANCE_M:
                continue
            targeting_ally = int(obj.get('attackTarget') or obj.get('target') or 0) in (party_gids | set(self.active_mercs.keys()))
            score = (0 if targeting_ally else 1, d)
            if score < best_score:
                best_score = score
                best_pair = (oid_int, obj)
        return best_pair

    def step(self, daemon, clients: list[dict], by_id: dict, now: float) -> None:
        if not self.active_mercs:
            return
        if (now - self._last_ai_step_at) < 1.5:
            return
        self._last_ai_step_at = now

        client_by_low: dict[str, dict] = {}
        for c in (clients or ()):
            g = c.get('guest') or {}
            cname = str(g.get('name') or c.get('name') or '').strip()
            if cname:
                client_by_low[cname.lower()] = c

        # 1. Enforce Ops / Party 4-slot cap across active groups
        seen_owners: set[str] = set()
        for m in list(self.active_mercs.values()):
            owner = str(m.get('owner') or '')
            if owner.lower() in seen_owners:
                continue
            seen_owners.add(owner.lower())
            members, is_ops = self.group_members_for(daemon, owner)
            if is_ops and len(members) > MAX_GROUP_SLOTS:
                self.enforce_party_cap(daemon, members, reason='Ops group > 4')
            else:
                self.enforce_party_cap(daemon, members, reason='party cap')

        if not self.active_mercs:
            return

        # 2. Deterministic AI follow, combat assist, healer triage, and hourly upkeep
        for mid in list(self.active_mercs.keys()):
            m = self.active_mercs.get(mid)
            if m is None:
                continue
            owner = str(m.get('owner') or '')
            oc = client_by_low.get(owner.lower())
            if oc is None:
                self._remove_merc_object(daemon, mid)
                continue

            mobj = (by_id or {}).get(mid)
            if mobj is not None and mobj.get('dead'):
                self._remove_merc_object(daemon, mid)
                daemon._say_to_player(owner, oc, f"[MERC FALLEN] {m['name']} fell in combat and has been dismissed.")
                continue
            if isinstance(mobj, dict) and mobj.get('pos'):
                m['pos'] = list(mobj['pos'])
            if isinstance(mobj, dict) and mobj.get('hp') is not None:
                m['hp'] = int(mobj['hp'])
            if isinstance(mobj, dict) and mobj.get('maxhp'):
                m['maxhp'] = int(mobj['maxhp'])

            # Upkeep check
            if now >= float(m.get('next_upkeep_at') or 0.0):
                cost = max(0, int(m.get('upkeep') or 0))
                wallet = self._credits_for(daemon, oc, owner)
                if cost > 0 and wallet < cost:
                    self._remove_merc_object(daemon, mid)
                    daemon._say_to_player(owner, oc, f"[MERC CONTRACT EXPIRED] {m['name']} departed (needed {cost} cr upkeep).")
                    continue
                upkeep_ok = True
                if cost > 0:
                    tref = str(int(oc['id'])) if oc.get('id') is not None else owner
                    try:
                        daemon._sandbox_op('grant', tref, 0, -cost, '-')
                    except RuntimeError:
                        upkeep_ok = False
                m['next_upkeep_at'] = now + (self.upkeep_interval_sec if upkeep_ok else min(60.0, self.upkeep_interval_sec))

            og = oc.get('guest') or {}
            opos = og.get('position') or (daemon.districts.get('hub_plaza') if hasattr(daemon, 'districts') else None) or [0.0, 0.0, 0.0]
            mpos = m.get('pos') or list(opos)
            dist_owner_now = math.dist(mpos[:2], opos[:2])

            # Hired-companion Force-Bond progression (Persistent Galaxy Tiers 1..10)
            bkey = m.get('force_bond_key')
            btier = int(m.get('force_bond_tier') or 0)
            if bkey and btier >= 1:
                cur_gid = int(og.get('id') or 0)
                prev_gid = int(m.get('force_bond_owner_gid') or 0)
                if cur_gid > 0 and cur_gid != prev_gid:
                    try:
                        daemon._sandbox_op('bond', cur_gid, int(mid), btier)
                        m['force_bond_owner_gid'] = cur_gid
                    except RuntimeError:
                        pass
                last_at = float(m.get('last_bond_tick_at') or now)
                elapsed_sec = max(0.0, float(now) - last_at)
                m['last_bond_tick_at'] = float(now)
                if elapsed_sec > 0.0 and btier < force_bond.HIRED_COMPANION_MAX_TIER:
                    prec_b = daemon._ensure_player(owner, mark_dirty=False)
                    bonds = prec_b.setdefault('hired_force_bonds', {})
                    st_b = force_bond.clean_state(bonds.get(bkey), max_tier=force_bond.HIRED_COMPANION_MAX_TIER)
                    mpw = getattr(daemon, 'bond_minutes_per_week', force_bond.DEFAULT_MINUTES_PER_WEEK)
                    within_b = force_bond.within_bond_distance(btier, dist_owner_now, same_area=True)
                    nxt_b, res_b = force_bond.progress(
                        st_b,
                        elapsed_sec / 60.0,
                        'high',
                        within_distance=within_b,
                        minutes_per_week=mpw,
                        max_tier=force_bond.HIRED_COMPANION_MAX_TIER,
                    )
                    if nxt_b != st_b:
                        bonds[bkey] = nxt_b
                        daemon._dirty_players.add(owner)
                    if res_b.get('advanced'):
                        new_tier = int(nxt_b['tier'])
                        m['force_bond_tier'] = new_tier
                        if cur_gid > 0:
                            try:
                                daemon._sandbox_op('bond', cur_gid, int(mid), new_tier)
                            except RuntimeError:
                                pass
                        daemon._save_players(names=[owner])
                        summary_b = force_bond.hired_companion_bond_summary(nxt_b, minutes_per_week=mpw)
                        boon = force_bond.COMBAT_BOON_TIERS.get(new_tier)
                        boon_note = f' ({boon.replace("_", " ")})' if boon else ''
                        daemon._say_to_player(
                            owner,
                            oc,
                            f"[FORCE-BOND] Bond with {m['name']} deepened to Tier {new_tier}{boon_note} "
                            f"(reach {summary_b['distance']}).",
                        )

            members, _ = self.group_members_for(daemon, owner)
            party_clients = [client_by_low[mn.lower()] for mn in members if mn.lower() in client_by_low]
            party_gids = {
                int((pc.get('guest') or {}).get('id') or 0)
                for pc in party_clients
                if (pc.get('guest') or {}).get('id')
            }

            # Healer triage pulse (0-Joule deterministic cooldown; 16s for non-healer Medic Interface droids)
            can_heal = (m.get('role') == 'healer') or bool(m.get('has_medic_interface'))
            heal_cd = MERC_HEAL_COOLDOWN_SEC if m.get('role') == 'healer' else MEDIC_INTERFACE_COOLDOWN_SEC
            if can_heal and now >= float(m.get('next_heal_at') or 0.0):
                wounded_target = None
                wounded_ratio = 0.76
                for pc in party_clients:
                    pg = pc.get('guest') or {}
                    pgid = int(pg.get('id') or 0)
                    pobj = (by_id or {}).get(pgid) or {}
                    cur_hp = int(pobj.get('hp') if pobj.get('hp') is not None else (pg.get('hp') or 0))
                    max_hp = max(1, int(pobj.get('maxhp') if pobj.get('maxhp') else (pg.get('maxHp') or pg.get('maxhp') or cur_hp)))
                    if cur_hp <= 0:
                        continue
                    ppos = pg.get('position') or opos
                    if math.dist(mpos[:2], ppos[:2]) > 18.0:
                        continue
                    ratio = cur_hp / float(max_hp)
                    if ratio < wounded_ratio:
                        wounded_ratio = ratio
                        wounded_target = (pc, pgid, cur_hp, max_hp, ppos)
                if wounded_target is not None:
                    w_c, w_gid, w_hp, w_max, w_pos = wounded_target
                    heal_amt = max(20, int(round(w_max * 0.20)))
                    new_hp = min(w_max, w_hp + heal_amt)
                    try:
                        daemon._sandbox_op('sethp', int(w_gid), int(new_hp))
                        try:
                            daemon.host.cmd(f'vfx 1011 {int(w_gid)} - 1.5')
                        except RuntimeError:
                            pass
                        m['next_heal_at'] = now + heal_cd
                        w_name = (w_c.get('guest') or {}).get('name') or w_c.get('name') or owner
                        daemon._say_to_player(w_name, w_c, f"[MERC HEAL] {m['name']} healed {w_name} (+{new_hp - w_hp} HP).")
                    except RuntimeError:
                        pass

            # Combat assist vs follow owner
            enemy_id, enemy_obj = self._find_nearest_hostile(by_id, mpos, party_gids)
            if enemy_id is not None and isinstance(enemy_obj, dict):
                try:
                    daemon.host.cmd(f'attack {int(enemy_id)} @{int(mid)}')
                except RuntimeError:
                    pass
                continue

            dist_owner = math.dist(mpos[:2], opos[:2])
            if dist_owner > MERC_FOLLOW_TELEPORT_M:
                try:
                    daemon._sandbox_op('move', int(mid), f'{float(opos[0]) + 1.8:.2f}', f'{float(opos[1]) + 1.2:.2f}', f'{float(opos[2]):.2f}')
                except RuntimeError:
                    pass
            elif dist_owner > MERC_FOLLOW_WALK_M:
                try:
                    daemon.host.cmd(f"moveto {float(opos[0]) + 1.5:.2f} {float(opos[1]) + 1.0:.2f} run=1 @{int(mid)}")
                except RuntimeError:
                    pass

    def handle_interact(self, daemon, cid: int, pname: str, role: str, target_id: int) -> bool:
        if not role.startswith('merc_'):
            return False
        m = self.active_mercs.get(int(target_id))
        guest = daemon._find_guest_by_name(daemon._latest_clients(), pname) if hasattr(daemon, '_latest_clients') else None
        if m is None:
            if guest is not None:
                daemon._say_to_player(pname, guest, f"[MERC] {pname}: mercenary is no longer contracted.")
            return True
        if str(m.get('owner') or '').lower() != str(pname or '').lower():
            if guest is not None:
                daemon._say_to_player(pname, guest, f"[MERC] {m['name']} serves {m['owner']}.")
            return True
        proto_line = f"\nProtocols: {' + '.join(m['protocol_names'])}" if m.get('protocol_names') else ''
        if m.get('is_lieutenant'):
            spec = {
                'button': 'Lieutenant',
                'title': settings_page._clip_utf8(f"LT: {str(m['name']).replace('—', '-')}", 40),
                'text': settings_page._clip_utf8(
                    f"{m.get('title') or 'Signature Lieutenant'} ({m['role'].title()})\n"
                    f"HP: {m.get('hp', 0)}/{m.get('maxhp', 0)} | Upkeep: {m.get('upkeep', 0)} cr/hr{proto_line}",
                    2000,
                ),
                'rows': [
                    '1. Quick Tactical Check-In',
                    settings_page._clip_utf8(f"2. Dismiss {str(m['name']).replace('—', '-')} to Quarters", 64),
                ],
                'back': 'Close',
            }
            daemon.send_remote_menu(
                int(cid),
                spec,
                [
                    lambda p=pname, g=guest: self.talk_to_lieutenant(daemon, g, p, 'Status check.'),
                    lambda p=pname, g=guest: daemon._say_to_player(p, g, self.dismiss_lieutenant(daemon, p)[1]),
                ],
                player_name=pname,
            )
            return True
        spec = {
            'button': 'Mercenary',
            'title': settings_page._clip_utf8(f"MERC: {str(m['name']).replace('—', '-')}", 40),
            'text': settings_page._clip_utf8(
                f"Role: {m['role'].title()} | HP: {m.get('hp', 0)}/{m.get('maxhp', 0)}\n"
                f"Upkeep: {m['upkeep']} cr/hr (0-Joule tactical AI){proto_line}",
                2000,
            ),
            'rows': [
                settings_page._clip_utf8(f"1. Dismiss {str(m['name']).replace('—', '-')}", 64),
                '2. Dismiss All My Mercenaries',
            ],
            'back': 'Close',
        }
        daemon.send_remote_menu(
            int(cid),
            spec,
            [
                lambda p=pname, g=guest, tid=int(target_id): daemon._say_to_player(
                    p, g, self.dismiss_for_owner(daemon, p, str(tid))[1]
                ),
                lambda p=pname, g=guest: daemon._say_to_player(
                    p, g, self.dismiss_for_owner(daemon, p, 'all')[1]
                ),
            ],
            player_name=pname,
        )
        return True

    def format_roster(self, daemon, owner: str) -> str:
        members, is_ops = self.group_members_for(daemon, owner)
        group_mercs = self.mercs_for_group(daemon, members)
        cap = 0 if (is_ops and len(members) > MAX_GROUP_SLOTS) else max_mercs_for_group(len(members))
        owned = self.mercs_for_owner(owner)
        if not owned:
            return (
                f"[MERC] {owner}: 0/{cap} personal merc slots used ({len(members)}/{MAX_GROUP_SLOTS} group humans, "
                f"{len(group_mercs)} group mercs). Hire or summon from the Comlink's mercenary screens."
            )
        desc = ', '.join(
            f"#{i + 1} {'[LT] ' if m.get('is_lieutenant') else ''}{m['name']} ({m['role']}, {m['hp']}/{m['maxhp']}HP)"
            + (f" [{' + '.join(m['protocol_names'])}]" if m.get('protocol_names') else '')
            + (f" [Bond T{int(m['force_bond_tier'])}]" if int(m.get('force_bond_tier') or 0) > 0 else '')
            for i, m in enumerate(owned)
        )
        return f"[MERC ROSTER] {owner} ({len(members) + len(group_mercs)}/{MAX_GROUP_SLOTS} group slots): {desc}"
