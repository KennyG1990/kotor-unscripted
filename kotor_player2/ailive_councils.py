"""Living Galaxy 4X Strategic Councils, Probabilistic Bannerlord Roll & Influence Book (`AILIVE-3`).

Ported from `KennyG1990/x4_AiLive` (`SPEC-409`, `SPEC-588`, `SPEC-608`, `aic_strategy.lua`,
`aic_influence.lua`):
- Stage 1 (Zero-LLM 4X Census): Deterministic census compiles factual `StratPictureText`
  dossiers (`0` LLM calls, `0` pre-scored advice). Idle galaxies with zero pressure
  spend `0` LLM calls/hour.
- Probabilistic Bannerlord Roll (`rng.randrange(100) < pressure`): Sittings trigger
  probabilistically from accumulated faction grievances and clear a faction's pressure
  only when that faction convenes.
- Stage 2 & Stage 3 + Offline `SPEC-409` Fallback: Batched LLM (or deterministic Stage 1
  scorer when capped/offline) selects from server-legal moves obeying
  `council_autonomy_mode` (`directives_only` default, `autonomous_skirmishes`,
  `full_autonomous`), passes strict Stage 3 legality checks (never hitting immutable HQs),
  and writes permanent entries to `<state_dir>/influence_book.json` for Comlink inspection.
"""
from __future__ import annotations

import collections
import json
import math
import os
from pathlib import Path
import random
import threading
import time

from . import conquest as conquest_mod
from . import factions as factions_mod
from .society_sim.caravans import clamp_unit_float, hub_zone_for_zone

COUNCIL_MOVES: tuple[str, ...] = (
    'launch_conquest_push',
    'reinforce_frontier',
    'post_war_contracts',
    'raise_rival_tariff',
    'dispatch_sabotage_op',
    'propose_ceasefire',
)

COUNCIL_AUTONOMY_MODES: tuple[str, ...] = (
    'directives_only',
    'autonomous_skirmishes',
    'full_autonomous',
)

_HOSTILE_MOVES: frozenset[str] = frozenset((
    'launch_conquest_push',
    'raise_rival_tariff',
    'dispatch_sabotage_op',
))
_ZONE_TARGET_MOVES: frozenset[str] = frozenset((
    'launch_conquest_push',
    'reinforce_frontier',
    'raise_rival_tariff',
    'dispatch_sabotage_op',
))

MAX_BOOK_ENTRIES = 64
MAX_ACTIVE_CONTRACTS = 12
MAX_ACTIVE_TARIFFS = 32


def _normalize_autonomy_mode(mode: str | None) -> str:
    low = str(mode or 'directives_only').strip().lower()
    if low in COUNCIL_AUTONOMY_MODES:
        return low
    return 'directives_only'


def compute_faction_grievances(
    conquest_snap: dict,
    faction_id: str,
    *,
    events: list[dict] | tuple[dict, ...] = (),
    base_pressure: float = 0.0,
    supply_signals: dict | None = None,
    galaxy_mode: str = 'k1',
) -> dict:
    """Compute factual 4X telemetry & grievance pressure (`0..100`) with zero LLM calls."""
    fid = str(faction_id or '').strip().lower()
    spec = factions_mod.FACTION_BY_ID.get(fid)
    rivals = set(spec.rivals) if spec else set()
    terrs = list((conquest_snap or {}).get('territories') or ())
    held_counts = dict((conquest_snap or {}).get('held_counts') or {})
    total_claimed = sum(int(v or 0) for v in held_counts.values())

    held_zones = [t['zone_id'] for t in terrs if str(t.get('owner') or '') == fid]
    contested_borders = [
        t for t in terrs
        if (str(t.get('owner') or '') == fid and t.get('challenger'))
        or str(t.get('challenger') or '') == fid
    ]
    underdog = bool(total_claimed > 0 and len(held_zones) == 0)

    beacon_losses = 0
    exposed_agents = 0
    harvester_shortages = 0
    supply_shortages = 0
    max_supply_shortage = 0.0
    grievance_by_faction: dict[str, int] = {}

    if isinstance(supply_signals, dict) and supply_signals:
        seen_hubs: set[str] = set()
        candidate_zones = list(held_zones)
        hq_z = factions_mod.hq_zone_for_mode(fid, galaxy_mode) if spec else ''
        if hq_z:
            candidate_zones.append(str(hq_z).strip().lower())
        for cz in candidate_zones:
            hz = hub_zone_for_zone(cz) or str(cz or '').strip().lower()
            if not hz or hz in seen_hubs:
                continue
            sig = supply_signals.get(hz)
            if sig is None and cz:
                sig = supply_signals.get(cz)
            if not isinstance(sig, dict):
                continue
            seen_hubs.add(hz)
            s_idx = clamp_unit_float(sig.get('shortage_index'), 0.0)
            if s_idx >= 0.35:
                supply_shortages += 1
                max_supply_shortage = max(max_supply_shortage, s_idx)

    for t in terrs:
        if str(t.get('owner') or '') == fid and t.get('challenger'):
            beacon_losses += 1
            chal = str(t['challenger'])
            grievance_by_faction[chal] = grievance_by_faction.get(chal, 0) + 25
        elif str(t.get('owner') or '') in rivals and int(t.get('progress') or 0) >= 50:
            ro = str(t['owner'])
            grievance_by_faction[ro] = grievance_by_faction.get(ro, 0) + 12

    for ev in events or ():
        if not isinstance(ev, dict):
            continue
        efid = str(ev.get('faction_id') or '').strip().lower()
        afid = str(ev.get('aggressor_faction') or '').strip().lower()
        ekind = str(ev.get('kind') or '').strip().lower()
        if efid != fid and afid != fid:
            continue
        amt = max(5, min(60, int(ev.get('severity') or 20)))
        if ekind in ('beacon_loss', 'zone_lost', 'flip_against'):
            beacon_losses += 1
        elif ekind in ('spy_exposed', 'sabotage_hit'):
            exposed_agents += 1
        elif ekind in ('harvester_shortage', 'supply_raid'):
            harvester_shortages += 1
        other = afid if efid == fid else efid
        if other and other != fid:
            grievance_by_faction[other] = grievance_by_faction.get(other, 0) + amt

    supply_pressure = min(15, int(round(max_supply_shortage * 15.0))) if supply_shortages > 0 else 0
    event_pressure = (
        sum(grievance_by_faction.values())
        + (18 if underdog else 0)
        + (harvester_shortages * 10)
        + supply_pressure
    )
    pressure = int(max(0, min(100, round(float(base_pressure or 0.0) + event_pressure))))

    ranked_rivals = sorted(
        grievance_by_faction.items(),
        key=lambda kv: (-kv[1], kv[0]),
    )
    rival_targets = [r[0] for r in ranked_rivals]
    for r in sorted(rivals):
        if r not in rival_targets and (r in held_counts or total_claimed > 0 or events):
            rival_targets.append(r)

    return {
        'faction_id': fid,
        'faction_name': spec.name if spec else fid,
        'short_name': spec.short_label if spec else fid,
        'held_zones': held_zones,
        'held_count': len(held_zones),
        'beacon_losses': beacon_losses,
        'contested_borders': [t['zone_id'] for t in contested_borders],
        'harvester_shortages': harvester_shortages,
        'supply_shortages': supply_shortages,
        'exposed_agents': exposed_agents,
        'underdog_status': underdog,
        'rival_targets': rival_targets[:4],
        'grievance_map': grievance_by_faction,
        'pressure': pressure,
    }


def run_zero_llm_census(
    conquest_mgr: conquest_mod.ConquestManager,
    *,
    pressure_map: dict[str, float] | None = None,
    events: list[dict] | tuple[dict, ...] = (),
    galaxy_mode: str = 'k1',
    now: float | None = None,
    supply_signals: dict | None = None,
) -> dict:
    """Run deterministic Stage 1 4X census across all 12 factions (`0` LLM calls)."""
    snap = conquest_mgr.galaxy_overview(now=now)
    dossiers: dict[str, dict] = {}
    out_pressure: dict[str, int] = {}
    for spec in factions_mod.FACTIONS:
        fid = spec.faction_id
        base_p = float((pressure_map or {}).get(fid, 0.0))
        g = compute_faction_grievances(
            snap,
            fid,
            events=events,
            base_pressure=base_p,
            supply_signals=supply_signals,
            galaxy_mode=galaxy_mode,
        )
        g['galaxy_mode'] = galaxy_mode
        supply_suffix = f" | SupplyShortages={g['supply_shortages']}" if g['supply_shortages'] > 0 else ''
        g['strat_picture_text'] = (
            f"Faction={g['faction_name']} | Held={g['held_count']} ({','.join(g['held_zones']) or 'none'}) | "
            f"Contested={','.join(g['contested_borders']) or 'none'} | BeaconLosses={g['beacon_losses']} | "
            f"Shortages={g['harvester_shortages']} | ExposedAgents={g['exposed_agents']} | "
            f"Underdog={g['underdog_status']} | Grievances={','.join(g['rival_targets']) or 'none'}"
            f"{supply_suffix}"
        )
        dossiers[fid] = g
        out_pressure[fid] = int(g['pressure'])
    return {
        'overview': snap,
        'dossiers': dossiers,
        'pressure': out_pressure,
        'llm_calls': 0,
    }


def probabilistic_council_roll(
    pressure_map: dict[str, float],
    *,
    max_sittings: int = 2,
    rng=None,
) -> list[str]:
    """Bannerlord probabilistic roll: sit iff `RandomInt(100) < pressure`, capped per census."""
    r = rng if rng is not None else random.Random()
    if isinstance(max_sittings, bool):
        cap = 2
    else:
        try:
            cap = max(1, int(max_sittings or 2))
        except (TypeError, ValueError, OverflowError):
            cap = 2
    raw_candidates: list[tuple[str, int]] = []
    for fid, p in (pressure_map or {}).items():
        if isinstance(p, bool) or p is None:
            continue
        try:
            pf = float(p)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(pf) or pf <= 0.0:
            continue
        raw_candidates.append((str(fid), int(round(pf))))
    candidates = sorted(raw_candidates, key=lambda kv: (-kv[1], kv[0]))
    chosen: list[str] = []
    for fid, p_val in candidates:
        if r.randrange(100) < max(0, min(100, p_val)):
            chosen.append(fid)
            if len(chosen) >= cap:
                break
    return chosen


def legal_moves_for_picture(
    picture: dict,
    *,
    conquest_mgr: conquest_mod.ConquestManager,
    autonomy_mode: str = 'directives_only',
    galaxy_mode: str = 'k1',
) -> list[dict]:
    """Enumerate strictly valid Council moves given `autonomy_mode`, locks, and immutable HQs."""
    mode = _normalize_autonomy_mode(autonomy_mode)
    fid = str(picture.get('faction_id') or '').strip().lower()
    snap = conquest_mgr.galaxy_overview()
    terrs = list(snap.get('territories') or ())
    open_zones = [
        t for t in terrs
        if not t.get('is_locked')
        and not conquest_mod.immutable_hq_owner(t['zone_id'], galaxy_mode)
    ]
    defend_zones = [t for t in terrs if str(t.get('owner') or '') == fid] or open_zones[:2]
    top_zone = (open_zones[0]['zone_id'] if open_zones else '')
    def_zone = (defend_zones[0]['zone_id'] if defend_zones else top_zone)
    rivals = list(picture.get('rival_targets') or ())
    top_rival = rivals[0] if rivals else ''

    moves: list[dict] = []
    if top_zone:
        moves.append({
            'move': 'post_war_contracts',
            'target_zone': top_zone,
            'target_faction': top_rival,
            'summary': f"Post mercenary & supply contracts for {top_zone}.",
        })
    if def_zone:
        moves.append({
            'move': 'reinforce_frontier',
            'target_zone': def_zone,
            'target_faction': '',
            'summary': f"Harden defense patrols at {def_zone}.",
        })
    if top_rival and top_zone:
        moves.append({
            'move': 'dispatch_sabotage_op',
            'target_zone': top_zone,
            'target_faction': top_rival,
            'summary': f"Dispatch covert sabotage against {top_rival} operations.",
        })
    if top_rival and not picture.get('beacon_losses'):
        moves.append({
            'move': 'propose_ceasefire',
            'target_zone': '',
            'target_faction': top_rival,
            'summary': f"Offer temporary frontier truce with {top_rival}.",
        })
    if mode in ('autonomous_skirmishes', 'full_autonomous') and top_rival and top_zone:
        moves.append({
            'move': 'raise_rival_tariff',
            'target_zone': top_zone,
            'target_faction': top_rival,
            'summary': f"Levy +10% frontier tariff on {top_rival} at {top_zone}.",
        })
    if mode == 'full_autonomous' and open_zones:
        push_target = next(
            (t['zone_id'] for t in open_zones if str(t.get('owner') or '') != fid),
            open_zones[0]['zone_id'],
        )
        moves.append({
            'move': 'launch_conquest_push',
            'target_zone': push_target,
            'target_faction': top_rival,
            'summary': f"Launch autonomous beacon offensive in {push_target}.",
        })
    return moves


def stage1_deterministic_scorer(picture: dict, legal_moves: list[dict]) -> dict:
    """`SPEC-409` offline Stage 1 fallback picking the highest-priority legal move deterministically."""
    if not legal_moves:
        return {
            'chosen_move': 'propose_ceasefire',
            'target_zone': '',
            'target_faction': '',
            'casus_belli': f"{picture.get('short_name', 'Council')} holds reserve readiness with no valid flashpoints.",
            'source': 'stage1_offline',
        }
    by_kind = {m['move']: m for m in legal_moves}
    picked = None
    reason = ''
    if picture.get('beacon_losses') and 'reinforce_frontier' in by_kind:
        picked = by_kind['reinforce_frontier']
        reason = f"Respond to {picture['beacon_losses']} contested beacon threat(s) on {picked['target_zone']}."
    elif picture.get('underdog_status') and 'launch_conquest_push' in by_kind:
        picked = by_kind['launch_conquest_push']
        reason = f"Underdog surge offensive to claim foothold at {picked['target_zone']}."
    elif picture.get('rival_targets') and 'raise_rival_tariff' in by_kind:
        picked = by_kind['raise_rival_tariff']
        reason = f"Retaliatory trade tariffs levied against {picked['target_faction']}."
    elif picture.get('exposed_agents') and 'dispatch_sabotage_op' in by_kind:
        picked = by_kind['dispatch_sabotage_op']
        reason = f"Counter-intelligence strike after {picture['exposed_agents']} exposed asset(s)."
    elif 'post_war_contracts' in by_kind:
        picked = by_kind['post_war_contracts']
        reason = f"Mobilize aligned freelancers via war contracts in {picked['target_zone']}."
    else:
        picked = legal_moves[0]
        reason = picked.get('summary') or 'Maintain strategic faction posture.'

    return {
        'chosen_move': picked['move'],
        'target_zone': str(picked.get('target_zone') or ''),
        'target_faction': str(picked.get('target_faction') or ''),
        'casus_belli': ' '.join(reason.split()).replace('—', '-')[:140],
        'source': 'stage1_offline',
    }


def validate_council_move(
    move_payload: dict,
    picture: dict,
    *,
    conquest_mgr: conquest_mod.ConquestManager,
    autonomy_mode: str = 'directives_only',
    galaxy_mode: str = 'k1',
) -> dict:
    """Stage 3 deterministic legality verifier for Faction Council decrees (`AILIVE-3`)."""
    mode = _normalize_autonomy_mode(autonomy_mode)
    if move_payload is None:
        payload = {}
    elif isinstance(move_payload, dict):
        payload = move_payload
    else:
        return {'ok': False, 'reason': 'Council move payload must be a JSON object.', 'move': ''}
    pic = picture if isinstance(picture, dict) else {}
    move = str(payload.get('chosen_move') or '').strip()
    tzone = str(payload.get('target_zone') or '').strip().lower()
    tfac = str(payload.get('target_faction') or '').strip().lower()
    fid = str(pic.get('faction_id') or '').strip().lower()
    spec = factions_mod.FACTION_BY_ID.get(fid)
    known_rivals = set(spec.rivals) if spec else set()
    grievance_rivals = set(pic.get('rival_targets') or ())

    if move not in COUNCIL_MOVES:
        return {'ok': False, 'reason': f"Unknown Council move '{move}'.", 'move': move}
    if move == 'launch_conquest_push' and mode != 'full_autonomous':
        return {'ok': False, 'reason': f"Move 'launch_conquest_push' disallowed in autonomy mode '{mode}'.", 'move': move}
    if move == 'raise_rival_tariff' and mode == 'directives_only':
        return {'ok': False, 'reason': "Move 'raise_rival_tariff' disallowed in 'directives_only' mode.", 'move': move}

    if tzone:
        if conquest_mod.immutable_hq_owner(tzone, galaxy_mode):
            return {'ok': False, 'reason': f"Target '{tzone}' is an immutable faction HQ sanctuary.", 'move': move}
        ok_c, why_c = conquest_mod.is_contestable_zone(tzone, galaxy_mode)
        if not ok_c:
            return {'ok': False, 'reason': why_c or f"Zone '{tzone}' is not contestable.", 'move': move}
        t_rec = conquest_mgr.get_territory(tzone)
        if move == 'launch_conquest_push' and t_rec and t_rec.get('is_locked'):
            return {'ok': False, 'reason': f"Zone '{tzone}' is stabilization-locked.", 'move': move}
    elif move in _ZONE_TARGET_MOVES:
        return {'ok': False, 'reason': f"Move '{move}' requires a valid contestable target_zone.", 'move': move}

    if move in _HOSTILE_MOVES and tfac:
        if tfac == fid:
            return {'ok': False, 'reason': 'Faction cannot target itself with hostile decree.', 'move': move}
        if tfac not in known_rivals and tfac not in grievance_rivals:
            return {'ok': False, 'reason': f"No rivalry or grievance pressure justifies targeting '{tfac}'.", 'move': move}

    return {'ok': True, 'reason': '', 'move': move}


def convene_faction_council(
    picture: dict,
    *,
    conquest_mgr: conquest_mod.ConquestManager,
    ai_router=None,
    autonomy_mode: str = 'directives_only',
    galaxy_mode: str = 'k1',
) -> dict:
    """Convene one faction sitting via batched Stage 2 LLM (or `SPEC-409` Stage 1 fallback)."""
    legal = legal_moves_for_picture(
        picture, conquest_mgr=conquest_mgr, autonomy_mode=autonomy_mode, galaxy_mode=galaxy_mode,
    )
    fallback = stage1_deterministic_scorer(picture, legal)
    if ai_router is not None and hasattr(ai_router, 'has_live_backend') and ai_router.has_live_backend() and hasattr(ai_router, 'run_council_sitting'):
        proposal = ai_router.run_council_sitting(picture, legal, fallback=fallback)
    else:
        proposal = dict(fallback)
    if not isinstance(proposal, dict):
        check = {'ok': False, 'reason': 'Council LLM proposal must be a JSON object.', 'move': ''}
        source = 'llm_invalid'
    else:
        check = validate_council_move(
            proposal, picture, conquest_mgr=conquest_mgr, autonomy_mode=autonomy_mode, galaxy_mode=galaxy_mode,
        )
        source = str(proposal.get('source') or 'stage1_offline')
    return {
        'faction_id': picture['faction_id'],
        'faction_name': picture['faction_name'],
        'short_name': picture['short_name'],
        'legal_candidates': [m['move'] for m in legal],
        'proposal': proposal,
        'valid': check['ok'],
        'reason': check['reason'],
        'source': source,
    }


class CouncilManager:
    """Cluster-wide 4X Faction Council coordinator & persistent Comlink Influence Book."""

    def __init__(
        self,
        state_dir,
        *,
        conquest_mgr: conquest_mod.ConquestManager,
        config,
        ai_router=None,
        lock=None,
        rng=None,
        caravan_sim=None,
    ):
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self.conquest_mgr = conquest_mgr
        self.config = config
        self.ai_router = ai_router
        self.caravan_sim = caravan_sim
        self.lock = lock if lock is not None else threading.RLock()
        self.rng = rng if rng is not None else random.Random()
        self._book_path = self.state_dir / 'influence_book.json'
        self._pending_events: list[dict] = []
        self._inflight_factions: set[str] = set()
        self._completed_entries: collections.deque[dict] = collections.deque()
        self._state = self._load_unlocked()

    def _empty_state(self) -> dict:
        return {
            'version': 1,
            'last_census_at': 0.0,
            'pressure': {s.faction_id: 0 for s in factions_mod.FACTIONS},
            'entries': [],
            'active_tariffs': [],
            'active_contracts': [],
            'stats': {'censuses': 0, 'sittings': 0, 'rejected': 0, 'offline_fallbacks': 0},
        }

    def _load_unlocked(self) -> dict:
        if not self._book_path.is_file():
            return self._empty_state()
        try:
            raw = json.loads(self._book_path.read_text(encoding='utf-8'))
            if isinstance(raw, dict):
                st = self._empty_state()
                st.update(raw)
                return st
        except (OSError, ValueError, TypeError):
            pass
        return self._empty_state()

    def _prune_expired_tariffs_unlocked(self, ts: float) -> list[dict]:
        kept = [
            tr for tr in (self._state.get('active_tariffs') or ())
            if isinstance(tr, dict) and float(tr.get('expires_at') or 0.0) > ts
        ][-MAX_ACTIVE_TARIFFS:]
        self._state['active_tariffs'] = kept
        return kept

    def _save_unlocked(self, *, now: float | None = None) -> None:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        self._state['entries'] = list(self._state.get('entries') or ())[-MAX_BOOK_ENTRIES:]
        self._state['active_contracts'] = list(self._state.get('active_contracts') or ())[-MAX_ACTIVE_CONTRACTS:]
        if now is not None:
            self._prune_expired_tariffs_unlocked(float(now))
        else:
            self._state['active_tariffs'] = [
                tr for tr in (self._state.get('active_tariffs') or ()) if isinstance(tr, dict)
            ][-MAX_ACTIVE_TARIFFS:]
        txt = json.dumps(self._state, separators=(',', ':'), ensure_ascii=True)
        tmp = self.state_dir / f'.influence_book.tmp-{os.getpid()}'
        tmp.write_text(txt, encoding='utf-8')
        os.replace(tmp, self._book_path)

    def record_world_event(self, event: dict) -> None:
        if not isinstance(event, dict):
            return
        with self.lock:
            self._pending_events.append(dict(event))
            self._pending_events = self._pending_events[-64:]

    def get_tariff_modifier(self, zone_id: str, faction_id: str, *, now: float | None = None) -> float:
        ts = float(time.time() if now is None else now)
        zid = str(zone_id or '').strip().lower()
        fid = str(faction_id or '').strip().lower()
        delta = 0.0
        with self.lock:
            for tr in self._prune_expired_tariffs_unlocked(ts):
                if tr.get('zone_id') == zid and tr.get('target_faction') == fid:
                    delta = max(delta, float(tr.get('delta') or 0.0))
        return min(0.25, delta)

    def recent_book_entries(self, limit: int = 12) -> list[dict]:
        with self.lock:
            return [dict(e) for e in (self._state.get('entries') or ())[-max(1, int(limit or 12)):]][::-1]

    def summary_snapshot(self) -> dict:
        with self.lock:
            return {
                'enabled': bool(getattr(self.config, 'council_enabled', True)),
                'autonomy_mode': _normalize_autonomy_mode(getattr(self.config, 'council_autonomy_mode', 'directives_only')),
                'cadence_minutes': int(getattr(self.config, 'council_cadence_minutes', 10) or 10),
                'stats': dict(self._state.get('stats') or {}),
                'pressure': dict(self._state.get('pressure') or {}),
                'entries_count': len(self._state.get('entries') or ()),
                'active_tariffs_count': len(self._state.get('active_tariffs') or ()),
                'active_contracts': list(self._state.get('active_contracts') or ()),
            }

    def _finalize_sitting_unlocked(
        self,
        fid: str,
        pic: dict,
        sitting: dict,
        ts: float,
        *,
        autonomy_mode: str = 'directives_only',
    ) -> dict:
        prop = sitting.get('proposal') if isinstance(sitting.get('proposal'), dict) else {}
        move = prop.get('chosen_move', '')
        tz = prop.get('target_zone', '')
        tf = prop.get('target_faction', '')
        if sitting.get('valid'):
            outcome = self._apply_legal_decree(fid, move, tz, tf, ts)
            self._state.setdefault('pressure', {})[fid] = 0
        else:
            outcome = f"rejected: {sitting.get('reason') or 'invalid'}"

        entry = {
            'ts': round(ts, 2),
            'faction_id': fid,
            'faction_name': sitting.get('faction_name') or conquest_mod.faction_short_name(fid),
            'short_name': sitting.get('short_name') or conquest_mod.faction_short_name(fid),
            'autonomy_mode': str(sitting.get('autonomy_mode') or autonomy_mode or 'directives_only'),
            'legal_candidates': list(sitting.get('legal_candidates') or ()),
            'chosen_move': move,
            'target_zone': tz,
            'target_faction': tf,
            'casus_belli': str(prop.get('casus_belli') or '')[:150],
            'outcome': outcome,
            'accepted': bool(sitting.get('valid')),
            'source': sitting.get('source') or 'stage1_offline',
        }
        stats = self._state.setdefault('stats', {'censuses': 0, 'sittings': 0, 'rejected': 0, 'offline_fallbacks': 0})
        stats['sittings'] = int(stats.get('sittings') or 0) + 1
        if not entry['accepted']:
            stats['rejected'] = int(stats.get('rejected') or 0) + 1
        if entry['source'] == 'stage1_offline':
            stats['offline_fallbacks'] = int(stats.get('offline_fallbacks') or 0) + 1
        self._state.setdefault('entries', []).append(entry)
        return entry

    def drain_completed_sittings(self) -> list[dict]:
        """Drain completed asynchronous council LLM sittings safely on the main loop."""
        if self.ai_router is not None and hasattr(self.ai_router, 'drain_completed'):
            try:
                self.ai_router.drain_completed()
            except Exception:
                pass
        with self.lock:
            out = list(self._completed_entries)
            self._completed_entries.clear()
        return out

    def maybe_tick_census(
        self,
        *,
        now: float | None = None,
        force: bool = False,
        async_dispatch: bool = False,
    ) -> list[dict]:
        """Run periodic zero-LLM census + Bannerlord roll; returns newly recorded Influence Book entries."""
        ts = float(time.time() if now is None else now)
        drained = self.drain_completed_sittings() if async_dispatch else []
        if not bool(getattr(self.config, 'council_enabled', True)):
            return drained
        cadence_sec = max(60.0, float(getattr(self.config, 'council_cadence_minutes', 10) or 10) * 60.0)
        with self.lock:
            last_at = float(self._state.get('last_census_at') or 0.0)
            if not force and last_at > 0.0 and (ts - last_at) < cadence_sec:
                return drained
            events = list(self._pending_events)
            self._pending_events.clear()
            prev_pressure = dict(self._state.get('pressure') or {})

        gmode = getattr(self.config, 'galaxy_mode', 'k1') or 'k1'
        autonomy = _normalize_autonomy_mode(getattr(self.config, 'council_autonomy_mode', 'directives_only'))
        supply_signals = None
        if self.caravan_sim is not None:
            try:
                supply_signals = self.caravan_sim.council_supply_signals()
            except Exception:
                supply_signals = None
        census = run_zero_llm_census(
            self.conquest_mgr,
            pressure_map=prev_pressure,
            events=events,
            galaxy_mode=gmode,
            now=ts,
            supply_signals=supply_signals,
        )
        pressure_now = dict(census['pressure'])
        to_sit = probabilistic_council_roll(pressure_now, max_sittings=2, rng=self.rng)

        if async_dispatch and self.ai_router is not None and hasattr(self.ai_router, 'submit_async'):
            dispatched_fids: list[str] = []
            with self.lock:
                self._state['last_census_at'] = round(ts, 2)
                self._state['pressure'] = pressure_now
                stats = self._state.setdefault('stats', {'censuses': 0, 'sittings': 0, 'rejected': 0, 'offline_fallbacks': 0})
                stats['censuses'] = int(stats.get('censuses') or 0) + 1
                slots_left = max(0, 2 - len(self._inflight_factions))
                for fid in to_sit:
                    if slots_left <= 0:
                        break
                    if fid not in self._inflight_factions:
                        self._inflight_factions.add(fid)
                        dispatched_fids.append(fid)
                        slots_left -= 1
                self._save_unlocked()

            for fid in dispatched_fids:
                pic = census['dossiers'][fid]

                def _worker(p=pic, am=autonomy, gm=gmode):
                    return convene_faction_council(
                        p,
                        conquest_mgr=self.conquest_mgr,
                        ai_router=self.ai_router,
                        autonomy_mode=am,
                        galaxy_mode=gm,
                    )

                def _on_done(sitting_res, *, _fid=fid, _pic=pic, _ts=ts, _am=autonomy, _gm=gmode):
                    res = sitting_res if isinstance(sitting_res, dict) else convene_faction_council(
                        _pic,
                        conquest_mgr=self.conquest_mgr,
                        ai_router=None,
                        autonomy_mode=_am,
                        galaxy_mode=_gm,
                    )
                    with self.lock:
                        try:
                            entry = self._finalize_sitting_unlocked(
                                _fid, _pic, res, _ts, autonomy_mode=_am,
                            )
                            self._save_unlocked(now=_ts)
                            self._completed_entries.append(entry)
                        finally:
                            self._inflight_factions.discard(_fid)

                ok_q, reason = self.ai_router.submit_async(
                    f'council:{fid}',
                    'council',
                    _worker,
                    _on_done,
                    fallback=None,
                    timeout_sec=22.0,
                    bypass_cooldown=True,
                )
                if not ok_q:
                    if reason != 'in_flight':
                        offline_res = convene_faction_council(
                            pic,
                            conquest_mgr=self.conquest_mgr,
                            ai_router=None,
                            autonomy_mode=autonomy,
                            galaxy_mode=gmode,
                        )
                        with self.lock:
                            try:
                                entry = self._finalize_sitting_unlocked(
                                    fid, pic, offline_res, ts, autonomy_mode=autonomy,
                                )
                                self._save_unlocked(now=ts)
                                drained.append(entry)
                            finally:
                                self._inflight_factions.discard(fid)
            return drained

        sittings: list[tuple[str, dict, dict]] = []
        for fid in to_sit:
            pic = census['dossiers'][fid]
            sitting = convene_faction_council(
                pic,
                conquest_mgr=self.conquest_mgr,
                ai_router=self.ai_router,
                autonomy_mode=autonomy,
                galaxy_mode=gmode,
            )
            sittings.append((fid, pic, sitting))

        new_entries: list[dict] = list(drained)
        with self.lock:
            self._state['last_census_at'] = round(ts, 2)
            self._state['pressure'] = pressure_now
            stats = self._state.setdefault('stats', {'censuses': 0, 'sittings': 0, 'rejected': 0, 'offline_fallbacks': 0})
            stats['censuses'] = int(stats.get('censuses') or 0) + 1
            for fid, pic, sitting in sittings:
                new_entries.append(
                    self._finalize_sitting_unlocked(fid, pic, sitting, ts, autonomy_mode=autonomy)
                )
            self._save_unlocked(now=ts)
        return new_entries

    def _apply_legal_decree(self, fid: str, move: str, tzone: str, tfac: str, ts: float) -> str:
        short = conquest_mod.faction_short_name(fid)
        with self.lock:
            if move == 'post_war_contracts':
                self._state.setdefault('active_contracts', []).append({
                    'faction_id': fid,
                    'zone_id': tzone,
                    'title': f"{short}: Secure {tzone}",
                    'issued_at': round(ts, 2),
                })
                return f"contract posted in {tzone}"
            if move == 'reinforce_frontier':
                return f"frontier patrols reinforced at {tzone}"
            if move == 'raise_rival_tariff':
                self._prune_expired_tariffs_unlocked(ts)
                self._state.setdefault('active_tariffs', []).append({
                    'issuer': fid,
                    'zone_id': tzone,
                    'target_faction': tfac,
                    'delta': 0.10,
                    'expires_at': round(ts + 1800.0, 2),
                })
                self._state['active_tariffs'] = self._state['active_tariffs'][-MAX_ACTIVE_TARIFFS:]
                return f"+10% tariff on {tfac or 'rivals'} in {tzone}"
            if move == 'dispatch_sabotage_op':
                self._state.setdefault('active_contracts', []).append({
                    'faction_id': fid,
                    'zone_id': tzone,
                    'title': f"{short}: Sabotage {tfac or 'Rival'}",
                    'issued_at': round(ts, 2),
                })
                return f"sabotage directive against {tfac} in {tzone}"
            if move == 'propose_ceasefire':
                return f"ceasefire envoy sent to {tfac or 'frontier'}"
            if move == 'launch_conquest_push' and tzone:
                res = self.conquest_mgr.apply_beacon_action(
                    tzone, f'Council:{fid}', fid, delta=12.5, bypass_cooldown=True, now=ts,
                )
                return str(res.get('message') or f"conquest push on {tzone}")[:120]
        return 'decree logged'
