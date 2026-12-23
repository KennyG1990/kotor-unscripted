"""12-Faction Open-Galaxy Territory Control, Control Beacons & Immutable HQs (`CONQUEST-1`).

Design guarantees:
- All 12 joinable factions (`factions.FACTIONS`) can contest and claim any non-HQ frontier,
  contested, or wilds zone on any planet across K1, K2, and combined galaxy modes.
- Every joinable faction's HQ (`immutable_hq_owner`), plus spaceport landing bays, cantinas,
  the Ebon Hawk, flashpoints, and raids are permanently immutable sanctuaries.
- Anti-deadlock 2-slot Control Beacon tug-of-war (`owner` vs active leading `challenger`)
  prevents 12-way fractional stagnation without granting raw PvP HP/DMG combat buffs.
- Anti-overextension garrison vulnerability + idle upkeep decay prevent mega-empire lockouts,
  while `0`-territory factions receive automatic Last Stand Underdog Surge bonuses.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from functools import wraps
import json
import logging
import math
import os
from pathlib import Path
import random
import shutil
import sqlite3
import threading
import time

from . import cluster_store as store_mod
from . import factions as factions_mod
from . import sandbox as sandbox_mod
from . import territory_storage


_PAUSED = '[CONQUEST] Territory updates paused. Check territory storage and retry.'


def _paused_action() -> dict:
    return {
        'ok': False,
        'flipped': False,
        'reason': 'storage_unavailable',
        'message': _PAUSED,
    }


def _guarded(refused_factory):
    """Reload a fresh snapshot under the manager lock and pause cleanly on unavailable storage."""
    def decorate(action):
        @wraps(action)
        def apply(self, *args, **kwargs):
            if self._nested():
                return refused_factory(self)
            with self.lock:
                try:
                    self._load_unlocked()
                    return action(self, *args, **kwargs)
                except (territory_storage.Unavailable, sqlite3.Error, OSError):
                    self._pause()
                    return refused_factory(self)
        return apply
    return decorate

CONQUEST_SAVE_VERSION = 1
CONTESTABLE_KINDS: frozenset[str] = frozenset(('frontier', 'contested', 'wilds'))
NON_CONTESTABLE_SAFE_KINDS: frozenset[str] = frozenset(('hq', 'sanctuary', 'city', 'cantina', 'ship'))
INSTANCED_KINDS: frozenset[str] = frozenset(('flashpoint', 'raid'))
UNTAMED_WILDS_ZONES: frozenset[str] = sandbox_mod.UNTAMED_WILDS_ZONES
CONTESTABLE_WARFRONT_ZONES: frozenset[str] = sandbox_mod.CONTESTABLE_WARFRONT_ZONES

STABILIZATION_LOCK_SEC = 7200.0     # 2 hours post-capture stabilization lock
BEACON_ACTION_COOLDOWN_SEC = 20.0   # per-player per-beacon throttle
DEFAULT_BEACON_STEP = 12.5          # base % push per beacon activation (~8-25 min skirmish)
WAR_KILL_BASE_PRESSURE = 6.0        # % pressure per hostile camp/patrol/war kill
OVEREXTENSION_THRESHOLD = 3         # >= 3 held territories scales vulnerability & idle upkeep decay
UPKEEP_GRACE_SEC = 1800.0           # 30m post-lock idle grace before overextended decay ticks
UPKEEP_DECAY_PER_HOUR = 30.0        # % stability erosion per idle hour past threshold
MAX_CAPTURE_HISTORY = 32
RALLY_WARRANT_DURATION_SEC = 600.0
RALLY_WARRANT_COOLDOWN_SEC = 900.0
RALLY_WARRANT_BONUS_MULT = 1.20

PLC_CONQUEST_BEACON = 53            # PLC_InfoTerm (K1+K2 slim upright pylon)

OCCUPYING_PATROL_ROSTERS: dict[str, dict[str, tuple[str, ...]]] = {
    'jedi_order': {'k1': ('n_jedimemm', 'n_jedimemf'), 'k2': ('n_jedimemm', 'n_jedimemf')},
    'sith_academy': {'k1': ('g_sithtroop01', 'g_sithcomm01', 'g_darkjedi01'), 'k2': ('g_sithtroop01', 'g_sithcomm01', 'g_darkjedi01')},
    'hidden_beks': {'k1': ('g_hidbekgang01', 'g_hidbekgang02'), 'k2': ('g_thug01', 'n_commm')},
    'black_vulkars': {'k1': ('g_blkvulkgang01', 'g_blkvulkgang02'), 'k2': ('g_thug02', 'g_gammorean01')},
    'the_exchange': {'k1': ('g_thug01', 'g_gammorean01', 'g_thug02'), 'k2': ('g_thug01', 'g_gammorean01', 'g_thug02')},
    'hunters_lodge': {'k1': ('n_rodian', 'g_mandalor01', 'g_combatdroid01'), 'k2': ('n_rodian', 'g_mandalor01', 'g_combatdroid01')},
    'czerka_corp': {'k1': ('n_czerkaoff', 'g_assaultdroid01', 'g_combatdroid01'), 'k2': ('n_czerkaoff', 'g_assaultdroid01', 'g_combatdroid01')},
    'sand_people': {'k1': ('g_tuskenmale01', 'g_tuskenmale02', 'g_tuskenmale03'), 'k2': ('g_tuskenmale01', 'g_tuskenmale02', 'g_tuskenmale03')},
    'wookiee_resistance': {'k1': ('g_wookiemale01', 'g_wookiefemale01', 'g_wookiemale02'), 'k2': ('g_wookiemale01', 'g_wookiefemale01', 'g_wookiemale02')},
    'genoharadan': {'k1': ('g_darkjedi01', 'g_thug02', 'n_rodian'), 'k2': ('g_darkjedi01', 'g_thug02', 'n_rodian')},
    'republic_fleet': {'k1': ('n_repsold', 'n_repoff'), 'k2': ('n_repsold', 'n_repoff')},
    'mandalorians': {'k1': ('g_mandalor01', 'g_mandalor02', 'g_mandalor03'), 'k2': ('g_mandalor01', 'g_mandalor02', 'g_mandalor03')},
}

FIELD_QUARTERMASTER_UTCS: dict[str, dict[str, str]] = {
    'jedi_order': {'k1': 'n_jedicounm', 'k2': 'n_jedicounm'},
    'sith_academy': {'k1': 'n_sithcomm', 'k2': 'n_sithcomm'},
    'hidden_beks': {'k1': 'n_commm', 'k2': 'n_commm'},
    'black_vulkars': {'k1': 'g_thug03', 'k2': 'g_thug03'},
    'the_exchange': {'k1': 'n_twilekm', 'k2': 'n_twilekm'},
    'hunters_lodge': {'k1': 'n_rodian', 'k2': 'n_rodian'},
    'czerka_corp': {'k1': 'n_czerkaoff', 'k2': 'n_czerkaoff'},
    'sand_people': {'k1': 'n_tusken', 'k2': 'n_tusken'},
    'wookiee_resistance': {'k1': 'n_wookiem', 'k2': 'n_wookiem'},
    'genoharadan': {'k1': 'n_darkjedim', 'k2': 'n_darkjedim'},
    'republic_fleet': {'k1': 'n_repoff', 'k2': 'n_repoff'},
    'mandalorians': {'k1': 'n_mandalorian', 'k2': 'n_mandalorian'},
}


@dataclass(frozen=True)
class ImmutableHqSpec:
    faction_id: str
    faction_name: str
    short_label: str
    hq_zone: str
    planet: str
    galaxy_mode: str


def _normalize_mode(galaxy_mode: str | None) -> str:
    mode = str(galaxy_mode or 'k1').strip().lower()
    if mode not in ('k1', 'k2', 'combined'):
        return 'k1'
    return mode


def immutable_hq_owner(zone_id: str, galaxy_mode: str = 'combined') -> str:
    """Return canonical `faction_id` if `zone_id` is any joinable faction's immutable HQ, else `''`.

    Checks the active `galaxy_mode` mapping first, then verifies both K1 and K2 HQ zones so
    no joinable faction's home base can ever be captured or locked out under any mode.
    """
    zid = str(zone_id or '').strip().lower()
    if not zid:
        return ''
    mode = _normalize_mode(galaxy_mode)
    for spec in factions_mod.FACTIONS:
        if factions_mod.hq_zone_for_mode(spec.faction_id, mode) == zid:
            return spec.faction_id
    for spec in factions_mod.FACTIONS:
        if spec.hq_zone == zid or getattr(spec, 'k2_hq_zone', '') == zid:
            return spec.faction_id
    return ''


def immutable_hq_registry(galaxy_mode: str = 'combined') -> tuple[ImmutableHqSpec, ...]:
    """Return immutable HQ descriptors for all 12 joinable factions."""
    mode = _normalize_mode(galaxy_mode)
    out = []
    for spec in factions_mod.FACTIONS:
        hq_z = factions_mod.hq_zone_for_mode(spec.faction_id, mode)
        zspec = sandbox_mod.ZONE_BY_ID.get(hq_z)
        planet = zspec.planet if zspec is not None else spec.planet
        out.append(
            ImmutableHqSpec(
                faction_id=spec.faction_id,
                faction_name=spec.name,
                short_label=spec.short_label,
                hq_zone=hq_z,
                planet=planet,
                galaxy_mode=mode,
            )
        )
    return tuple(out)


def is_contestable_zone(zone_id: str, galaxy_mode: str = 'k1') -> tuple[bool, str]:
    """Return `(True, 'ok')` only if `zone_id` is a non-HQ contestable frontier/contested/wilds map."""
    zid = str(zone_id or '').strip().lower()
    if not zid:
        return False, 'unknown_zone'
    mode = _normalize_mode(galaxy_mode)
    if immutable_hq_owner(zid, mode):
        return False, 'hq_immutable_sanctuary'
    zspec = sandbox_mod.ZONE_BY_ID.get(zid)
    if zspec is None:
        return False, 'unknown_zone'
    if zspec.kind in INSTANCED_KINDS:
        return False, 'instanced_zone'
    if zspec.kind in NON_CONTESTABLE_SAFE_KINDS or bool(zspec.is_safe_zone):
        return False, 'safe_sanctuary'
    if zid in UNTAMED_WILDS_ZONES:
        return False, 'untamed_wilds'
    if mode == 'k1' and zspec.game_id != 'k1':
        return False, 'wrong_galaxy_mode'
    if mode == 'k2' and zspec.game_id != 'k2':
        return False, 'wrong_galaxy_mode'
    if zspec.kind in CONTESTABLE_KINDS and zid in CONTESTABLE_WARFRONT_ZONES:
        return True, 'ok'
    return False, 'not_contestable'


def contestable_zones(galaxy_mode: str = 'k1') -> tuple[sandbox_mod.SandboxZoneSpec, ...]:
    """Return ordered tuple of all contestable territory `SandboxZoneSpec`s for `galaxy_mode`."""
    mode = _normalize_mode(galaxy_mode)
    return tuple(
        z for z in sandbox_mod.SANDBOX_ZONES
        if is_contestable_zone(z.zone_id, mode)[0]
    )


def overextension_vulnerability(held_count: int) -> float:
    """Return incoming capture vulnerability multiplier when holding `>= OVEREXTENSION_THRESHOLD` zones."""
    n = max(0, int(held_count or 0))
    if n < OVEREXTENSION_THRESHOLD:
        return 1.0
    excess = n - (OVEREXTENSION_THRESHOLD - 1)
    return round(min(2.5, 1.0 + 0.35 * excess), 3)


def underdog_capture_multiplier(held_count: int) -> float:
    """Return capture-rate multiplier for factions with 0-1 held territories (Last Stand Underdog Surge)."""
    n = max(0, int(held_count or 0))
    if n == 0:
        return 1.6
    if n == 1:
        return 1.25
    return 1.0


def underdog_reward_bonus(held_count: int) -> dict:
    """Return XP / credit War Bond multipliers for underdog factions without altering PvP combat stats."""
    n = max(0, int(held_count or 0))
    if n == 0:
        return {'xp_mult': 1.35, 'credit_mult': 1.25, 'surge_label': 'Last Stand Surge'}
    if n == 1:
        return {'xp_mult': 1.15, 'credit_mult': 1.10, 'surge_label': 'Frontier Push'}
    return {'xp_mult': 1.0, 'credit_mult': 1.0, 'surge_label': 'Standard'}


def player_primary_faction(prec: dict, *, preferred_faction: str = '') -> str:
    """Resolve player's active joinable `faction_id`, returning `''` for unaligned characters."""
    if not isinstance(prec, dict):
        return ''
    affs = [
        str(fid).strip().lower()
        for fid in (prec.get('affiliations') or ())
        if str(fid).strip().lower() in factions_mod.FACTION_BY_ID
    ]
    pref = str(preferred_faction or prec.get('active_conquest_faction') or '').strip().lower()
    if pref and pref in affs:
        return pref
    if affs:
        return affs[-1]
    legacy = str(prec.get('faction') or '').strip().lower()
    if bool(prec.get('awakened')):
        if legacy == 'jedi':
            return 'jedi_order'
        if legacy == 'sith':
            return 'sith_academy'
    return ''


def _place_words(zone_id) -> str:
    from . import world_news as news_mod
    return news_mod.place_of(str(zone_id or '')) or str(zone_id or 'frontier')


def faction_short_name(faction_id: str) -> str:
    fid = str(faction_id or '').strip().lower()
    if not fid:
        return 'Neutral'
    spec = factions_mod.FACTION_BY_ID.get(fid)
    return spec.short_label if spec is not None else fid


def progress_bar(progress: float, *, width: int = 10) -> str:
    """Render an ASCII KotOR-font-safe `[#####.....] 50%` gauge."""
    w = max(4, int(width))
    pct = max(0.0, min(100.0, float(progress or 0.0)))
    filled = int(round((pct / 100.0) * w))
    filled = max(0, min(w, filled))
    return f"[{'#' * filled}{'.' * (w - filled)}] {int(round(pct))}%"


def _safe_float(val, default: float = 0.0, *, lo: float | None = None, hi: float | None = None) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return default
    if not math.isfinite(num):
        return default
    if lo is not None and num < lo:
        return lo
    if hi is not None and num > hi:
        return hi
    return num


def _format_duration_short(sec: float) -> str:
    s = max(0, int(math.ceil(float(sec or 0.0))))
    if s >= 3600:
        h = s // 3600
        m = (s % 3600) // 60
        return f'{h}h {m:02d}m'
    if s >= 60:
        m = s // 60
        rem = s % 60
        return f'{m}m {rem:02d}s'
    return f'{s}s'


class ConquestManager:
    """Cluster-shared, atomic territory state engine for all 12 joinable factions."""

    def __init__(
        self,
        state_dir,
        *,
        galaxy_mode: str = 'k1',
        lock=None,
        cluster_store=None,
        cooldown_sec: float = BEACON_ACTION_COOLDOWN_SEC,
        stabilization_lock_sec: float = STABILIZATION_LOCK_SEC,
        capture_step: float = DEFAULT_BEACON_STEP,
        upkeep_grace_sec: float = UPKEEP_GRACE_SEC,
        upkeep_decay_per_hour: float = UPKEEP_DECAY_PER_HOUR,
    ):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.galaxy_mode = _normalize_mode(galaxy_mode)
        self.lock = lock if lock is not None else threading.RLock()
        self.cluster_store = (
            cluster_store
            if cluster_store is not None
            else store_mod.ClusterStore(self.state_dir, lock=self.lock, keep_open=False)
        )
        self._owns_cluster_store = cluster_store is None
        self.cooldown_sec = max(0.0, _safe_float(cooldown_sec, BEACON_ACTION_COOLDOWN_SEC))
        self.stabilization_lock_sec = max(0.0, _safe_float(stabilization_lock_sec, STABILIZATION_LOCK_SEC))
        self.capture_step = max(0.5, _safe_float(capture_step, DEFAULT_BEACON_STEP, lo=0.5, hi=100.0))
        self.upkeep_grace_sec = max(0.0, _safe_float(upkeep_grace_sec, UPKEEP_GRACE_SEC))
        self.upkeep_decay_per_hour = max(0.0, _safe_float(upkeep_decay_per_hour, UPKEEP_DECAY_PER_HOUR))
        self._loaded_save_seq = -1
        self._revision = None
        self._paused = False
        self.data = self._empty_state()
        if not self._nested():
            with self.lock:
                try:
                    self._load_unlocked()
                except (territory_storage.Unavailable, sqlite3.Error, OSError):
                    self._pause()

    def _nested(self) -> bool:
        return store_mod.transaction_held(self.lock) or store_mod.transaction_held(self.cluster_store.lock)

    def _pause(self) -> None:
        self.data = self._empty_state()
        self.data['territories'] = {}
        self._loaded_save_seq = -1
        self._revision = None
        if not self._paused:
            logging.getLogger(__name__).warning(_PAUSED)
            self._paused = True

    def _paused_overview(self) -> dict:
        return {
            'galaxy_mode': self.galaxy_mode,
            'territories': [],
            'held_counts': {spec.faction_id: 0 for spec in factions_mod.FACTIONS},
            'underdog_factions': [],
            'overextended_factions': {},
            'immutable_hqs': [],
            'history': [],
            'paused': True,
        }

    def _conquest_path(self) -> Path:
        return self.state_dir / 'conquest.json'

    def _backup_path(self) -> Path:
        return self.state_dir / 'conquest.json.bak'

    @staticmethod
    def _empty_territory(zone_spec: sandbox_mod.SandboxZoneSpec) -> dict:
        return {
            'zone_id': zone_spec.zone_id,
            'planet': zone_spec.planet,
            'label': str(zone_spec.label).replace('—', '-'),
            'kind': zone_spec.kind,
            'game_id': zone_spec.game_id,
            'owner': '',
            'challenger': '',
            'progress': 0.0,
            'challenger_pressure': {},
            'upkeep_strain': 0.0,
            'locked_until': 0.0,
            'captured_at': 0.0,
            'last_activity_at': 0.0,
            'last_upkeep_at': 0.0,
            'capture_count': 0,
            'rally_faction': '',
            'rally_until': 0.0,
            'rally_issued_by': '',
        }

    def _empty_state(self) -> dict:
        territories = {
            z.zone_id: self._empty_territory(z)
            for z in contestable_zones(self.galaxy_mode)
        }
        return {
            'version': CONQUEST_SAVE_VERSION,
            'galaxy_mode': self.galaxy_mode,
            'save_seq': 0,
            'territories': territories,
            'cooldowns': {},
            'rally_cooldowns': {},
            'history': [],
        }

    @staticmethod
    def _atomic_write_text(path: Path, text: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = None
        try:
            nonce = f'{os.getpid()}_{threading.get_ident()}_{random.randint(1000, 9999)}'
            tmp = path.with_name(f'{path.name}.{nonce}.tmp')
            with tmp.open('w', encoding='utf-8') as fh:
                fh.write(text)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, path)
            tmp = None
        finally:
            if tmp is not None:
                try:
                    tmp.unlink(missing_ok=True)
                except OSError:
                    pass

    @classmethod
    def _sanitize_territory(cls, zid: str, raw: dict | None) -> dict | None:
        zspec = sandbox_mod.ZONE_BY_ID.get(str(zid or '').strip().lower())
        if zspec is None:
            return None
        base = cls._empty_territory(zspec)
        if not isinstance(raw, dict):
            return base
        owner = str(raw.get('owner') or '').strip().lower()
        if owner not in factions_mod.FACTION_BY_ID:
            owner = ''
        base['owner'] = owner

        cp_clean: dict[str, float] = {}
        raw_cp = raw.get('challenger_pressure')
        if isinstance(raw_cp, dict):
            for fid, pval in raw_cp.items():
                cfid = str(fid or '').strip().lower()
                if cfid not in factions_mod.FACTION_BY_ID or cfid == owner:
                    continue
                val = _safe_float(pval, 0.0, lo=0.0, hi=100.0)
                if val > 0.0:
                    cp_clean[cfid] = round(val, 4)

        pref_chal = str(raw.get('challenger') or '').strip().lower()
        if cp_clean:
            top_fid = max(
                sorted(cp_clean),
                key=lambda f: (cp_clean[f], 1 if f == pref_chal else 0),
            )
            base['challenger'] = top_fid
            base['progress'] = round(min(100.0, cp_clean[top_fid]), 3)
            base['challenger_pressure'] = cp_clean
        else:
            # Backward compat if only scalar progress/challenger present
            if pref_chal in factions_mod.FACTION_BY_ID and pref_chal != owner:
                prog = _safe_float(raw.get('progress'), 0.0, lo=0.0, hi=100.0)
                if prog > 0.0:
                    base['challenger'] = pref_chal
                    base['progress'] = round(prog, 3)
                    base['challenger_pressure'] = {pref_chal: round(prog, 4)}

        base['upkeep_strain'] = round(_safe_float(raw.get('upkeep_strain'), 0.0, lo=0.0, hi=100.0), 3)
        base['locked_until'] = _safe_float(raw.get('locked_until'), 0.0, lo=0.0)
        base['captured_at'] = _safe_float(raw.get('captured_at'), 0.0, lo=0.0)
        base['last_activity_at'] = _safe_float(raw.get('last_activity_at'), 0.0, lo=0.0)
        base['last_upkeep_at'] = _safe_float(raw.get('last_upkeep_at'), 0.0, lo=0.0)
        try:
            base['capture_count'] = max(0, int(raw.get('capture_count') or 0))
        except (TypeError, ValueError):
            base['capture_count'] = 0
        rfid = str(raw.get('rally_faction') or '').strip().lower()
        base['rally_faction'] = rfid if rfid in factions_mod.FACTION_BY_ID else ''
        base['rally_until'] = _safe_float(raw.get('rally_until'), 0.0, lo=0.0)
        base['rally_issued_by'] = str(raw.get('rally_issued_by') or '').strip()[:32]
        return base

    def _parse_file(self, path: Path) -> dict | None:
        if not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding='utf-8'))
        except Exception:
            return None
        if not isinstance(raw, dict) or not isinstance(raw.get('territories'), dict):
            return None
        return raw

    def _load_unlocked(self) -> dict:
        state = self._empty_state()
        store = self.cluster_store
        read = store.load_conquest_unlocked if (store.lock is self.lock) else store.load_conquest
        raw, rev = read(with_revision=True)
        if isinstance(raw, dict):
            state['save_seq'] = max(0, int(raw.get('save_seq') or 0))
            raw_terrs = raw.get('territories') or {}
            # Preserve valid existing territories (including combined/other mode entries)
            for zid, trec in raw_terrs.items():
                nzid = str(zid or '').strip().lower()
                ok_any, _ = is_contestable_zone(nzid, 'combined')
                if not ok_any:
                    continue
                san = self._sanitize_territory(nzid, trec)
                if san is not None:
                    state['territories'][nzid] = san
            # Ensure active galaxy_mode territories are always present
            for zspec in contestable_zones(self.galaxy_mode):
                if zspec.zone_id not in state['territories']:
                    state['territories'][zspec.zone_id] = self._empty_territory(zspec)

            raw_cds = raw.get('cooldowns')
            if isinstance(raw_cds, dict):
                cds = {}
                for k, v in raw_cds.items():
                    sk = str(k or '').strip().lower()
                    fv = _safe_float(v, -1.0, lo=0.0)
                    if sk and fv >= 0.0:
                        cds[sk] = fv
                state['cooldowns'] = cds

            raw_rcds = raw.get('rally_cooldowns')
            if isinstance(raw_rcds, dict):
                rcds = {}
                for k, v in raw_rcds.items():
                    sk = str(k or '').strip().lower()
                    fv = _safe_float(v, -1.0, lo=0.0)
                    if sk and fv >= 0.0:
                        rcds[sk] = fv
                state['rally_cooldowns'] = rcds

            raw_hist = raw.get('history')
            if isinstance(raw_hist, list):
                state['history'] = [dict(h) for h in raw_hist[-MAX_CAPTURE_HISTORY:] if isinstance(h, dict)]

        self.data = state
        self._loaded_save_seq = int(state.get('save_seq') or 0)
        self._revision = rev
        self._paused = False
        return state

    def _refresh_if_external_unlocked(self) -> None:
        self._load_unlocked()

    def _save_unlocked(self) -> None:
        if self._nested() or self._paused:
            raise territory_storage.Unavailable('Territory registry unavailable.')
        payload = copy.deepcopy(self.data)
        payload['save_seq'] = int(payload.get('save_seq') or 0) + 1
        # Keep cooldowns compact
        cds = payload.get('cooldowns') or {}
        if len(cds) > 512:
            # Drop lowest expiry timestamps first
            payload['cooldowns'] = dict(sorted(cds.items(), key=lambda kv: kv[1], reverse=True)[:256])
        if len(payload.get('history') or ()) > MAX_CAPTURE_HISTORY:
            payload['history'] = list(payload['history'])[-MAX_CAPTURE_HISTORY:]

        expected, self._revision = self._revision, None
        store = self.cluster_store
        save = store.save_conquest_unlocked if (store.lock is self.lock) else store.save_conquest
        new_rev = save(payload, expected=expected)
        self.data = payload
        self._revision = new_rev
        self._loaded_save_seq = int(payload['save_seq'])

    def _held_counts_unlocked(self) -> dict[str, int]:
        counts = {spec.faction_id: 0 for spec in factions_mod.FACTIONS}
        for zid, t in (self.data.get('territories') or {}).items():
            ok, _ = is_contestable_zone(zid, self.galaxy_mode)
            if not ok:
                continue
            owner = str(t.get('owner') or '').strip().lower()
            if owner in counts:
                counts[owner] += 1
        return counts

    def _territory_snapshot_unlocked(self, t: dict, held: dict[str, int], ts: float) -> dict:
        owner = str(t.get('owner') or '')
        locked_until = float(t.get('locked_until') or 0.0)
        rem_lock = max(0.0, locked_until - ts)
        owner_held = held.get(owner, 0) if owner else 0
        out = dict(t)
        out['challenger_pressure'] = dict(t.get('challenger_pressure') or {})
        out['owner_name'] = faction_short_name(owner)
        out['challenger_name'] = faction_short_name(out.get('challenger') or '') if out.get('challenger') else ''
        out['is_locked'] = rem_lock > 0.0
        out['lock_remaining_sec'] = round(rem_lock, 2)
        out['overextension_mult'] = overextension_vulnerability(owner_held) if owner else 1.0
        out['progress_bar'] = progress_bar(out.get('progress') or 0.0)
        r_until = float(t.get('rally_until') or 0.0)
        r_rem = max(0.0, r_until - ts)
        out['rally_active'] = r_rem > 0.0 and bool(t.get('rally_faction'))
        out['rally_faction'] = str(t.get('rally_faction') or '') if r_rem > 0.0 else ''
        out['rally_remaining_sec'] = round(r_rem, 2)
        return out

    @_guarded(lambda self: dict(self.data))
    def reload(self) -> dict:
        return dict(self.data)

    @_guarded(lambda _self: {spec.faction_id: 0 for spec in factions_mod.FACTIONS})
    def held_counts(self) -> dict[str, int]:
        return self._held_counts_unlocked()

    @_guarded(lambda _self: None)
    def get_territory(self, zone_id: str, *, now: float | None = None) -> dict | None:
        zid = str(zone_id or '').strip().lower()
        ts = _safe_float(time.time() if now is None else now, time.time(), lo=0.0)
        t = (self.data.get('territories') or {}).get(zid)
        if t is None:
            return None
        held = self._held_counts_unlocked()
        return self._territory_snapshot_unlocked(t, held, ts)

    @_guarded(lambda self: self._paused_overview())
    def galaxy_overview(self, *, now: float | None = None) -> dict:
        ts = _safe_float(time.time() if now is None else now, time.time(), lo=0.0)
        held = self._held_counts_unlocked()
        terrs = []
        for z in contestable_zones(self.galaxy_mode):
            t = (self.data.get('territories') or {}).get(z.zone_id)
            if t is None:
                t = self._empty_territory(z)
                self.data['territories'][z.zone_id] = t
            terrs.append(self._territory_snapshot_unlocked(t, held, ts))
        underdogs = [fid for fid, cnt in held.items() if cnt == 0]
        overextended = {
            fid: overextension_vulnerability(cnt)
            for fid, cnt in held.items()
            if cnt >= OVEREXTENSION_THRESHOLD
        }
        hqs = [
            {
                'faction_id': h.faction_id,
                'short_label': h.short_label,
                'hq_zone': h.hq_zone,
                'planet': h.planet,
            }
            for h in immutable_hq_registry(self.galaxy_mode)
        ]
        return {
            'galaxy_mode': self.galaxy_mode,
            'territories': terrs,
            'held_counts': held,
            'underdog_factions': underdogs,
            'overextended_factions': overextended,
            'immutable_hqs': hqs,
            'history': [dict(h) for h in (self.data.get('history') or ())[-MAX_CAPTURE_HISTORY:]],
        }

    def _apply_pressure_unlocked(
        self,
        *,
        zone_id: str,
        player_name: str,
        faction_id: str,
        delta: float | None,
        ts: float,
        source: str,
        enforce_cooldown: bool,
    ) -> dict:
        zid = str(zone_id or '').strip().lower()
        pname = str(player_name or '').strip() or 'Traveller'
        fid = str(faction_id or '').strip().lower()

        if isinstance(ts, bool) or not math.isfinite(ts) or ts < 0.0:
            return {'ok': False, 'reason': 'invalid_timestamp', 'zone_id': zid, 'message': 'Invalid conquest clock timestamp.'}

        if delta is not None:
            if isinstance(delta, bool):
                return {'ok': False, 'reason': 'invalid_delta', 'zone_id': zid, 'message': 'Capture pressure must be a finite positive number.'}
            try:
                raw_d = float(delta)
            except (TypeError, ValueError):
                return {'ok': False, 'reason': 'invalid_delta', 'zone_id': zid, 'message': 'Capture pressure must be a finite positive number.'}
            if not math.isfinite(raw_d) or raw_d <= 0.0:
                return {'ok': False, 'reason': 'invalid_delta', 'zone_id': zid, 'message': 'Capture pressure must be finite and > 0.'}
            step_base = min(1000.0, raw_d)
        else:
            step_base = self.capture_step

        ok_zone, zone_reason = is_contestable_zone(zid, self.galaxy_mode)
        if not ok_zone:
            hq_owner = immutable_hq_owner(zid, self.galaxy_mode)
            if zone_reason == 'hq_immutable_sanctuary' and hq_owner:
                msg = (
                    f"[CONQUEST] {zid} is the immutable sanctuary HQ of {faction_short_name(hq_owner)} "
                    "and can never be captured or eliminated."
                )
            else:
                msg = f"[CONQUEST] {zid} is not a contestable territory ({zone_reason})."
            return {'ok': False, 'reason': zone_reason, 'zone_id': zid, 'hq_owner': hq_owner, 'message': msg}

        if not fid:
            return {
                'ok': False,
                'reason': 'unaligned_player',
                'zone_id': zid,
                'message': (
                    f"{pname}: you have no Faction affiliation yet. Visit a faction HQ "
                    "Recruiter to complete a Lore Induction Trial first."
                ),
            }
        if fid not in factions_mod.FACTION_BY_ID:
            return {
                'ok': False,
                'reason': 'unknown_faction',
                'zone_id': zid,
                'message': f"{pname}: unknown faction '{fid}'.",
            }

        terrs = self.data.setdefault('territories', {})
        t = terrs.get(zid)
        if t is None:
            zspec = sandbox_mod.ZONE_BY_ID[zid]
            t = self._empty_territory(zspec)
            terrs[zid] = t

        locked_until = float(t.get('locked_until') or 0.0)
        if ts < locked_until:
            rem = locked_until - ts
            return {
                'ok': False,
                'reason': 'stabilization_locked',
                'zone_id': zid,
                'owner': t.get('owner') or '',
                'remaining_sec': round(rem, 2),
                'message': (
                    f"[STABILIZED] {t['label']} is under post-capture protection "
                    f"({faction_short_name(t.get('owner') or '')}) for {_format_duration_short(rem)}."
                ),
            }

        cd_key = f"{pname.lower()}:{zid}"
        cds = self.data.setdefault('cooldowns', {})
        if enforce_cooldown and self.cooldown_sec > 0.0:
            ready_at = float(cds.get(cd_key, 0.0))
            if ts < ready_at:
                rem_cd = ready_at - ts
                return {
                    'ok': False,
                    'reason': 'beacon_cooldown',
                    'zone_id': zid,
                    'remaining_sec': round(rem_cd, 2),
                    'message': f"[BEACON] {pname}: tactical channel recharging ({int(math.ceil(rem_cd))}s).",
                }
            # Prune clearly expired cooldowns on ts forward movement
            for ck in list(cds):
                if float(cds[ck]) <= ts - self.cooldown_sec:
                    cds.pop(ck, None)
            cds[cd_key] = ts + self.cooldown_sec

        held = self._held_counts_unlocked()
        owner = str(t.get('owner') or '')
        actor_held = int(held.get(fid, 0))
        underdog_mult = underdog_capture_multiplier(actor_held)
        rewards = underdog_reward_bonus(actor_held)
        overext_mult = overextension_vulnerability(held.get(owner, 0)) if owner else 1.0

        t['last_activity_at'] = max(float(t.get('last_activity_at') or 0.0), ts)
        t['upkeep_strain'] = 0.0
        cp = dict(t.get('challenger_pressure') or {})
        rally_mult = (
            RALLY_WARRANT_BONUS_MULT
            if (ts < float(t.get('rally_until') or 0.0) and str(t.get('rally_faction') or '') == fid)
            else 1.0
        )

        if fid == owner:
            # Defend / fortify held sector by driving back challenger pressure
            cur_prog = float(t.get('progress') or 0.0)
            if cur_prog <= 0.0 and not cp:
                self._save_unlocked()
                return {
                    'ok': True,
                    'action': 'already_secure',
                    'source': source,
                    'zone_id': zid,
                    'owner': owner,
                    'previous_owner': owner,
                    'challenger': '',
                    'progress': 0.0,
                    'flipped': False,
                    'locked_until': locked_until,
                    'underdog_mult': 1.0,
                    'overext_mult': overext_mult,
                    'rally_mult': rally_mult,
                    'war_bonds': 15,
                    'xp_bonus': 60,
                    'message': (
                        f"[GARRISON SECURE] {pname} reinforced {t['label']} for "
                        f"{faction_short_name(owner)} (0% threat)."
                    ),
                }

            def_push = round(step_base * rally_mult, 4)
            for cfid in list(cp):
                nval = float(cp[cfid]) - def_push
                if nval <= 0.0:
                    cp.pop(cfid, None)
                else:
                    cp[cfid] = round(nval, 4)
            t['challenger_pressure'] = cp
            if cp:
                top_c = max(sorted(cp), key=lambda f: (cp[f], 1 if f == t.get('challenger') else 0))
                t['challenger'] = top_c
                t['progress'] = round(min(100.0, cp[top_c]), 3)
            else:
                t['challenger'] = ''
                t['progress'] = 0.0
            self._save_unlocked()
            return {
                'ok': True,
                'action': 'defend',
                'source': source,
                'zone_id': zid,
                'owner': owner,
                'previous_owner': owner,
                'challenger': t['challenger'],
                'progress': t['progress'],
                'flipped': False,
                'locked_until': float(t.get('locked_until') or 0.0),
                'underdog_mult': 1.0,
                'overext_mult': overext_mult,
                'rally_mult': rally_mult,
                'war_bonds': 35,
                'xp_bonus': 110,
                'message': (
                    f"[DEFENDED] {pname} pushed back {faction_short_name(owner)} threat at {t['label']} "
                    f"-> {progress_bar(t['progress'])}"
                ),
            }

        # Contest / claim as Challenger against current owner (or empty neutral zone)
        eff_push = round(step_base * underdog_mult * overext_mult * rally_mult, 4)
        prev_val = float(cp.get(fid, 0.0))
        new_val = min(100.0, prev_val + eff_push)
        cp[fid] = round(new_val, 4)

        prev_chal = str(t.get('challenger') or '')
        top_c = max(sorted(cp), key=lambda f: (cp[f], 1 if f == fid else (1 if f == prev_chal else 0)))
        t['challenger_pressure'] = cp
        t['challenger'] = top_c
        t['progress'] = round(min(100.0, cp[top_c]), 3)

        flipped = False
        prev_owner = owner
        if t['progress'] >= 100.0 and top_c:
            flipped = True
            t['owner'] = top_c
            t['challenger'] = ''
            t['progress'] = 0.0
            t['challenger_pressure'] = {}
            t['upkeep_strain'] = 0.0
            t['captured_at'] = ts
            t['locked_until'] = ts + self.stabilization_lock_sec
            t['capture_count'] = int(t.get('capture_count') or 0) + 1
            t['last_upkeep_at'] = t['locked_until']
            self.data.setdefault('history', []).append(
                {
                    'at': round(ts, 3),
                    'zone_id': zid,
                    'label': t['label'],
                    'previous_owner': prev_owner,
                    'new_owner': top_c,
                    'captured_by': pname,
                }
            )
            self._save_unlocked()
            wb = int(round(120 * rewards['credit_mult']))
            xp = int(round(450 * rewards['xp_mult']))
            prev_txt = f" from {faction_short_name(prev_owner)}" if prev_owner else ""
            msg = (
                f"[TERRITORY CAPTURED!] {faction_short_name(top_c)} claimed {t['label']}{prev_txt} "
                f"(led by {pname}; 2h stabilization lock active)!"
            )
            return {
                'ok': True,
                'action': 'capture',
                'source': source,
                'zone_id': zid,
                'owner': top_c,
                'previous_owner': prev_owner,
                'challenger': '',
                'progress': 0.0,
                'flipped': True,
                'locked_until': t['locked_until'],
                'underdog_mult': underdog_mult,
                'overext_mult': overext_mult,
                'war_bonds': wb,
                'xp_bonus': xp,
                'message': msg,
            }

        self._save_unlocked()
        wb = int(round(30 * rewards['credit_mult']))
        xp = int(round(120 * rewards['xp_mult']))
        surge_tag = f" [Underdog x{underdog_mult:.2f}]" if underdog_mult > 1.0 else ""
        over_tag = f" [Overext x{overext_mult:.2f}]" if overext_mult > 1.0 else ""
        msg = (
            f"[CONQUEST] {pname} rallied {faction_short_name(fid)} at {t['label']}: "
            f"Leader {faction_short_name(top_c)} {progress_bar(t['progress'])}{surge_tag}{over_tag}"
        )
        return {
            'ok': True,
            'action': 'contest',
            'source': source,
            'zone_id': zid,
            'owner': owner,
            'previous_owner': owner,
            'challenger': top_c,
            'progress': t['progress'],
            'flipped': False,
            'locked_until': float(t.get('locked_until') or 0.0),
            'underdog_mult': underdog_mult,
            'overext_mult': overext_mult,
            'rally_mult': rally_mult,
            'war_bonds': wb,
            'xp_bonus': xp,
            'message': msg,
        }

    @_guarded(lambda _self: _paused_action())
    def activate_rally_warrant(
        self,
        zone_id: str,
        player_name: str,
        faction_id: str,
        *,
        now: float | None = None,
    ) -> dict:
        """Issue an Officer Field Rally Warrant (+20% allied capture/defense speed for 10m)."""
        zid = str(zone_id or '').strip().lower()
        pname = str(player_name or '').strip() or 'Officer'
        fid = str(faction_id or '').strip().lower()
        ts = _safe_float(time.time() if now is None else now, time.time(), lo=0.0)
        ok_zone, zone_reason = is_contestable_zone(zid, self.galaxy_mode)
        if not ok_zone:
            return {'ok': False, 'reason': zone_reason, 'message': f"[WARRANT] {zid} is not a contestable Warfront ({zone_reason})."}
        if fid not in factions_mod.FACTION_BY_ID:
            return {'ok': False, 'reason': 'unknown_faction', 'message': f"[WARRANT] {pname}: unknown faction '{fid}'."}
        rcds = self.data.setdefault('rally_cooldowns', {})
        cd_key = f"{pname.lower()}:{fid}"
        ready_at = float(rcds.get(cd_key, 0.0))
        if ts < ready_at:
            rem = ready_at - ts
            return {
                'ok': False,
                'reason': 'rally_cooldown',
                'remaining_sec': round(rem, 2),
                'message': f"[WARRANT] {pname}: Officer Rally Warrant recharging ({_format_duration_short(rem)}).",
            }
        terrs = self.data.setdefault('territories', {})
        t = terrs.get(zid)
        if t is None:
            t = self._empty_territory(sandbox_mod.ZONE_BY_ID[zid])
            terrs[zid] = t
        t['rally_faction'] = fid
        t['rally_until'] = ts + RALLY_WARRANT_DURATION_SEC
        t['rally_issued_by'] = pname[:32]
        rcds[cd_key] = ts + RALLY_WARRANT_COOLDOWN_SEC
        self._save_unlocked()
        msg = (
            f"[RALLY WARRANT] Officer {pname} rallied {faction_short_name(fid)} at {t['label']} "
            f"(+20% beacon speed for 10m)!"
        )
        return {
            'ok': True,
            'zone_id': zid,
            'faction_id': fid,
            'rally_until': t['rally_until'],
            'rally_mult': RALLY_WARRANT_BONUS_MULT,
            'message': msg,
        }

    @_guarded(lambda _self: _paused_action())
    def apply_beacon_action(
        self,
        zone_id: str,
        player_name: str,
        faction_id: str,
        *,
        delta: float | None = None,
        now: float | None = None,
        bypass_cooldown: bool = False,
    ) -> dict:
        """Apply a player Control Beacon push or defense action atomically."""
        ts = float(time.time() if now is None else now)
        return self._apply_pressure_unlocked(
            zone_id=zone_id,
            player_name=player_name,
            faction_id=faction_id,
            delta=delta,
            ts=ts,
            source='beacon',
            enforce_cooldown=not bool(bypass_cooldown),
        )

    @_guarded(lambda _self: _paused_action())
    def award_war_kill_pressure(
        self,
        zone_id: str,
        player_name: str,
        faction_id: str,
        *,
        base_pressure: float = WAR_KILL_BASE_PRESSURE,
        now: float | None = None,
    ) -> dict:
        """Attribute minor Control Beacon pressure from hostile/PvP kills in a contested zone."""
        ts = float(time.time() if now is None else now)
        return self._apply_pressure_unlocked(
            zone_id=zone_id,
            player_name=player_name,
            faction_id=faction_id,
            delta=base_pressure,
            ts=ts,
            source='war_kill',
            enforce_cooldown=False,
        )

    @_guarded(lambda _self: [])
    def tick_upkeep(self, *, now: float | None = None) -> list[dict]:
        """Decay stagnant overextended (`>= 3` held zones) territories past lock + idle grace."""
        ts = _safe_float(time.time() if now is None else now, time.time(), lo=0.0)
        events: list[dict] = []
        held = self._held_counts_unlocked()
        changed = False
        terrs = self.data.get('territories') or {}
        # Process deterministically so losing one zone reduces held count for subsequent zones
        for zid in sorted(terrs):
            t = terrs[zid]
            owner = str(t.get('owner') or '')
            if not owner:
                continue
            owner_held = int(held.get(owner, 0))
            if owner_held < OVEREXTENSION_THRESHOLD:
                if float(t.get('upkeep_strain') or 0.0) > 0.0:
                    t['upkeep_strain'] = 0.0
                    t['last_upkeep_at'] = ts
                    changed = True
                continue
            locked_until = float(t.get('locked_until') or 0.0)
            if ts < locked_until:
                continue
            idle_anchor = max(locked_until, float(t.get('last_activity_at') or 0.0), float(t.get('captured_at') or 0.0))
            grace_end = idle_anchor + self.upkeep_grace_sec
            if ts <= grace_end:
                continue
            prev_upkeep = max(grace_end, float(t.get('last_upkeep_at') or 0.0))
            dt = max(0.0, ts - prev_upkeep)
            if dt <= 0.0:
                continue
            t['last_upkeep_at'] = ts
            changed = True
            excess = max(1, owner_held - (OVEREXTENSION_THRESHOLD - 1))
            gain = (dt / 3600.0) * self.upkeep_decay_per_hour * excess
            strain = min(100.0, float(t.get('upkeep_strain') or 0.0) + gain)
            t['upkeep_strain'] = round(strain, 3)
            if strain >= 100.0:
                prev_owner = owner
                t['owner'] = ''
                t['challenger'] = ''
                t['progress'] = 0.0
                t['challenger_pressure'] = {}
                t['upkeep_strain'] = 0.0
                t['locked_until'] = 0.0
                held[prev_owner] = max(0, held.get(prev_owner, 0) - 1)
                ev = {
                    'at': round(ts, 3),
                    'zone_id': zid,
                    'label': t['label'],
                    'previous_owner': prev_owner,
                    'new_owner': '',
                    'reason': 'overextension_upkeep_collapse',
                }
                self.data.setdefault('history', []).append(ev)
                events.append(ev)
        if changed:
            self._save_unlocked()
        return events

    def format_conquest_status(self, zone_id: str = '', *, now: float | None = None) -> list[str]:
        """Return chat-sized (`<= 160` chars) status lines for a zone or the whole War Map."""
        zid = str(zone_id or '').strip().lower()
        snap = self.galaxy_overview(now=now)
        if snap.get('paused'):
            return [_PAUSED]
        lines: list[str] = []
        if zid:
            t = next((x for x in snap['territories'] if x['zone_id'] == zid), None)
            if t is None:
                hq_own = immutable_hq_owner(zid, self.galaxy_mode)
                if hq_own:
                    return [f"[CONQUEST] {zid}: Immutable HQ sanctuary of {faction_short_name(hq_own)}."]
                return [f"[CONQUEST] {zid}: Safe or non-contestable sanctuary sector."]
            chal = f" vs {t['challenger_name']} {t['progress_bar']}" if t['challenger'] else f" ({t['progress_bar']})"
            lock_txt = f" [LOCK {_format_duration_short(t['lock_remaining_sec'])}]" if t['is_locked'] else ''
            lines.append(f"[WARFRONT] {t['label']}: {t['owner_name']}{chal}{lock_txt}"[:165])
            return lines

        leaders = sorted(
            ((fid, cnt) for fid, cnt in snap['held_counts'].items() if cnt > 0),
            key=lambda kv: (-kv[1], kv[0]),
        )
        lead_txt = ', '.join(f"{faction_short_name(f)}:{c}" for f, c in leaders[:6]) or 'All Frontier Zones Unclaimed'
        lines.append(f"[GALAXY WAR MAP] Holders: {lead_txt}"[:165])
        for t in snap['territories'][:5]:
            c_txt = f"->{t['challenger_name']} {int(round(t['progress']))}%" if t['challenger'] else ''
            l_txt = f" [LOCK]" if t['is_locked'] else ''
            lines.append(f"  {t['zone_id']}: {t['owner_name']}{c_txt}{l_txt}"[:165])
        return lines


def sync_zone_conquest_beacon(
    daemon,
    *,
    base_pt=None,
    walkable_pts=None,
    avoid_pts=None,
) -> dict | None:
    """Spawn clickable Control Beacon ONLY inside non-HQ contestable frontier/contested/wilds zones."""
    daemon.zone_conquest_beacon = None
    gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
    ok, _ = is_contestable_zone(daemon.zone.zone_id, gmode)
    if not ok:
        return None

    bpt = base_pt if base_pt is not None else (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
    bx, by, bz = float(bpt[0]), float(bpt[1]), float(bpt[2])
    clean_avoid = [
        (float(p[0]), float(p[1]))
        for p in (avoid_pts if avoid_pts is not None else (getattr(daemon, '_vendor_occupied_hub', None) or ()))
        if isinstance(p, (list, tuple)) and len(p) >= 2
    ]
    wpts = walkable_pts if walkable_pts is not None else (getattr(daemon, '_vendor_walkable_pts', None) or ())
    pool = [
        pt for pt in wpts
        if 4.0 <= math.hypot(float(pt[0]) - bx, float(pt[1]) - by) <= 14.0
        and all(math.hypot(float(pt[0]) - ax, float(pt[1]) - ay) >= 2.4 for ax, ay in clean_avoid)
    ]
    target_pt = pool[0] if pool else (bx + 4.8, by + 3.6, bz)
    rec = daemon._spawn_placeable_terminal(
        PLC_CONQUEST_BEACON,
        f'mmo_beacon_{daemon.zone.zone_id}',
        'conquest_beacon',
        target_pt,
        f'{daemon.zone.planet} Control Beacon',
        avoid_pts=clean_avoid,
    )
    if rec:
        daemon.zone_conquest_beacon = rec
        rpos = rec.get('pos') or target_pt
        if isinstance(avoid_pts, list):
            avoid_pts.append((float(rpos[0]), float(rpos[1])))
        if isinstance(getattr(daemon, '_vendor_occupied_hub', None), list):
            daemon._vendor_occupied_hub.append((float(rpos[0]), float(rpos[1])))
    return rec


def _despawn_entity(daemon, obj_id: int) -> None:
    if not obj_id:
        return
    try:
        daemon._sandbox_op('remove_object', int(obj_id))
        return
    except RuntimeError:
        pass
    try:
        daemon._sandbox_op('kill', int(obj_id))
    except RuntimeError:
        pass


def sync_zone_conquest_garrison(daemon, *, force_respawn: bool = False) -> dict:
    """Spawn/swap occupying Garrison Patrols (`npc_order`) + Field Quartermaster inside owned Warfronts."""
    cur = getattr(daemon, 'zone_garrison', None)
    if not isinstance(cur, dict):
        cur = {'owner': '', 'patrol_ids': [], 'quartermaster': None}
        daemon.zone_garrison = cur

    gmode = getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1'
    zid = getattr(getattr(daemon, 'zone', None), 'zone_id', '')
    ok, _ = is_contestable_zone(zid, gmode)
    cmgr = getattr(daemon, 'conquest_mgr', None)
    owner = ''
    if ok and cmgr is not None:
        snap = cmgr.get_territory(zid)
        owner = str((snap or {}).get('owner') or '').strip().lower()

    if not force_respawn and cur.get('owner') == owner:
        if not owner or cur.get('patrol_ids') or cur.get('quartermaster'):
            return cur

    for pid in list(cur.get('patrol_ids') or ()):
        _despawn_entity(daemon, int(pid))
    qm_cur = cur.get('quartermaster')
    if isinstance(qm_cur, dict) and qm_cur.get('id'):
        _despawn_entity(daemon, int(qm_cur['id']))

    new_state = {'owner': owner, 'patrol_ids': [], 'quartermaster': None}
    daemon.zone_garrison = new_state
    if not ok or owner not in OCCUPYING_PATROL_ROSTERS:
        return new_state

    game_id = str(getattr(getattr(daemon, 'zone', None), 'game_id', 'k1') or 'k1').strip().lower()
    epoch_key = 'k2' if game_id == 'k2' else 'k1'
    patrol_tpls = OCCUPYING_PATROL_ROSTERS[owner][epoch_key]
    qm_tpl = FIELD_QUARTERMASTER_UTCS.get(owner, {}).get(epoch_key, patrol_tpls[0])

    beacon = getattr(daemon, 'zone_conquest_beacon', None)
    bpos = (beacon.get('pos') if isinstance(beacon, dict) else None) or (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
    bx, by, bz = float(bpos[0]), float(bpos[1]), float(bpos[2])

    offsets = ((2.6, 1.4), (-2.6, 1.4))
    for idx in range(2):
        tpl = patrol_tpls[idx % len(patrol_tpls)]
        pt = (bx + offsets[idx][0], by + offsets[idx][1], bz)
        if hasattr(daemon, '_safe_point'):
            pt = daemon._safe_point(pt, clearance=0.8)
        try:
            sres = daemon._sandbox_op('spawn', tpl, f'{float(pt[0]):.2f}', f'{float(pt[1]):.2f}', f'{float(pt[2]):.2f}', 5, 160)
            nid = int((sres or {}).get('id') or 0)
            if nid > 0:
                try:
                    daemon._sandbox_op('npc_order', nid, owner)
                except RuntimeError:
                    pass
                try:
                    daemon._sandbox_op('tune_npc', nid, 160, '-', 'default', '-', '-')
                except RuntimeError:
                    pass
                new_state['patrol_ids'].append(nid)
        except RuntimeError:
            pass

    qm_pt = (bx + 1.8, by - 2.2, bz)
    if hasattr(daemon, '_safe_point'):
        qm_pt = daemon._safe_point(qm_pt, clearance=0.8)
    try:
        qres = daemon._sandbox_op('spawn', qm_tpl, f'{float(qm_pt[0]):.2f}', f'{float(qm_pt[1]):.2f}', f'{float(qm_pt[2]):.2f}', 5)
        qid = int((qres or {}).get('id') or 0)
        if qid > 0:
            try:
                daemon._sandbox_op('set_faction', qid, 5)
            except RuntimeError:
                pass
            try:
                daemon._sandbox_op('interact_register', qid, 'field_quartermaster')
            except RuntimeError:
                pass
            new_state['quartermaster'] = {
                'id': qid,
                'tpl': qm_tpl,
                'faction_id': owner,
                'name': f"{faction_short_name(owner)} Field Quartermaster",
                'pos': [float(qm_pt[0]), float(qm_pt[1]), float(qm_pt[2])],
            }
    except RuntimeError:
        pass
    return new_state


def apply_daemon_beacon_push(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    preferred_faction: str = '',
    now_ts: float | None = None,
) -> dict:
    """Execute a server-authoritative beacon action for `pname` and grant War Bonds / broadcasts."""
    from .mmo_server import admission
    if admission.service_blocked(daemon, pname):
        return {'ok': False, 'reason': 'transit_blocked', 'message': f'{pname}: hyperspace transit in progress - conquest actions unavailable until arrival.'}
    cmgr = getattr(daemon, 'conquest_mgr', None)
    if cmgr is None:
        return {'ok': False, 'reason': 'unavailable', 'message': 'Conquest system offline.'}
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    fid = player_primary_faction(prec, preferred_faction=preferred_faction)
    if fid:
        cen = factions_mod.censure_record(prec, fid, now=now_ts)
        if cen['status'] in ('probation', 'excommunicated'):
            msg = (
                f"[CENSURED] {pname}: {cen['status'].upper()} with {faction_short_name(fid)} "
                "- complete HQ Atonement Penance before operating Control Beacons."
            )
            daemon._say_to_player(pname, guest_entry, msg)
            return {'ok': False, 'reason': f"censure_{cen['status']}", 'message': msg}
    res = cmgr.apply_beacon_action(daemon.zone.zone_id, pname, fid, now=now_ts)
    if res.get('ok'):
        xp = int(res.get('xp_bonus') or 0)
        wb = int(res.get('war_bonds') or 0)
        if guest_entry is not None and (xp > 0 or wb > 0):
            daemon._grant_xp_and_credits(guest_entry, xp, wb)
        prec['conquest_actions'] = int(prec.get('conquest_actions') or 0) + 1
        if res.get('action') in ('contest', 'capture') and hasattr(daemon, '_set_beacon_contestant'):
            daemon._set_beacon_contestant(pname, guest_entry, True)
        if res.get('flipped'):
            prec['conquest_captures'] = int(prec.get('conquest_captures') or 0) + 1
            sync_zone_conquest_garrison(daemon, force_respawn=True)
        if hasattr(daemon, '_dirty_players'):
            daemon._dirty_players.add(pname)
        daemon._save_players()
        if res.get('flipped') and hasattr(daemon, 'broadcast_world_event'):
            prev = res.get('previous_owner')
            daemon.broadcast_world_event(
                res['message'], kind='conquest', zone_id=res.get('zone_id') or '', name=faction_short_name(res.get('owner')),
                key=f"conquest:{res.get('zone_id')}:{res.get('owner')}",
                what=(f"the {faction_short_name(res.get('owner'))} took control of the {_place_words(res.get('zone_id'))}"
                      + (f" from the {faction_short_name(prev)}" if prev else '')))
        else:
            daemon._say_to_player(pname, guest_entry, res['message'])
    else:
        daemon._say_to_player(pname, guest_entry, res.get('message') or f'{pname}: beacon action blocked.')
    return res


def apply_daemon_rally_warrant(
    daemon,
    cid: int,
    pname: str,
    guest_entry: dict,
    *,
    preferred_faction: str = '',
    now_ts: float | None = None,
) -> dict:
    """Issue a Stage-4 Officer Field Rally Warrant (+20% capture/defend speed) if not censured."""
    from .mmo_server import admission
    if admission.service_blocked(daemon, pname):
        return {'ok': False, 'reason': 'transit_blocked', 'message': f'{pname}: hyperspace transit in progress - conquest actions unavailable until arrival.'}
    cmgr = getattr(daemon, 'conquest_mgr', None)
    if cmgr is None:
        return {'ok': False, 'reason': 'unavailable', 'message': 'Conquest system offline.'}
    prec = daemon._ensure_player(pname, refresh_from_disk=True)
    fid = player_primary_faction(prec, preferred_faction=preferred_faction)
    if not fid:
        msg = f"{pname}: earn faction induction at an HQ before issuing Field Warrants."
        daemon._say_to_player(pname, guest_entry, msg)
        return {'ok': False, 'reason': 'unaligned_player', 'message': msg}
    snap = factions_mod.career_snapshot_for_player(prec, fid, now=now_ts)
    if not snap.get('can_use_officer_warrant'):
        if snap.get('censure_status') in ('probation', 'excommunicated'):
            msg = f"[CENSURED] {pname}: {snap['censure_status'].upper()} strips Officer Warrants until HQ Atonement."
            reason = f"censure_{snap['censure_status']}"
        else:
            msg = f"[WARRANT LOCKED] {pname}: requires Officer Stage 4 (450+ rep in {faction_short_name(fid)}; currently {snap.get('stage_name')})."
            reason = 'insufficient_career_stage'
        daemon._say_to_player(pname, guest_entry, msg)
        return {'ok': False, 'reason': reason, 'message': msg}
    res = cmgr.activate_rally_warrant(daemon.zone.zone_id, pname, fid, now=now_ts)
    if res.get('ok'):
        if hasattr(daemon, 'broadcast_world_event'):
            daemon.broadcast_world_event(
                res['message'], kind='conquest', zone_id=daemon.zone.zone_id, galaxy_wide=False,
                key=f"rally:{daemon.zone.zone_id}:{fid}", name=faction_short_name(fid),
                what=f"{pname} is rallying the {faction_short_name(fid)} to fight for this ground")
        else:
            daemon._say_to_player(pname, guest_entry, res['message'])
    else:
        daemon._say_to_player(pname, guest_entry, res.get('message') or f'{pname}: warrant failed.')
    return res
