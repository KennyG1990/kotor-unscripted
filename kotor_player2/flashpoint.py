"""Multi-Stage Co-Op Flashpoint Encounter Engine (`fp_enclave`).

Drives the 3-stage instanced dungeon encounter:
  Stage 1 (`Perimeter Minefield`): Click Rakatan Slicing Console (`mmo_slicing_console`) to detonate
    Volatile Perimeter Mine (`mmo_volatile_mine`) onto Sith guards (+250 XP, +150 cr).
  Stage 2 (`Defense Matrix Override`): Click Rakatan Defense Matrix (`mmo_turret_console`) to flip
    hostile Assault Droids to `Friendly1` (faction 2) against the Sith Overseer (+400 XP, +250 cr).
  Stage 3 (`Sanctum Boss: Archon Vaelor`): Spawns custom 3D model `Archon Vaelor` (`n_rakatboss`,
    fallback `g_darkjedi005`) with 80% DR Force Ward shattered via 2-player Force Combo.
  Stage 4 (`Flashpoint Cleared`): Awards Raid Unique (`g_w_lghtsbr06` + `g_w_sbrcrstl18`), persists
    to authoritative server vault (`sync_vault_snapshots`), and opens an Extraction Shuttle Terminal.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import random
import re
import time

from . import boss_checks as checks_mod
from . import mmo_raids as raids_mod
from .mmo_server import admission


# --- #268: callouts in plain words -----------------------------------------------------------------------------------
# A raid callout used to open with a bracket banner ("[SOAK FAILED (2/3)!] ..."). Players now hear the plain words; the
# raw line, numbers and all, goes to the admin list. Most tags only named the raid or said "mechanic"; the few that carry
# meaning become plain lead-in words.
_TAG_RE = re.compile(r'^\s*\[([^\]]{1,90})\]\s*')
_NUM_ASIDE_RE = re.compile(r'\s*\((?=[^)]*\d)[^)]*\)')
_CAPS_RE = re.compile(r"\b[A-Z][A-Z'-]{2,}\b")
_KEEP_CAPS = frozenset({'IFF', 'XP', 'HP', 'DPS', 'AOE', 'HK'})
_LOWER_CAPS = frozenset({'MUST', 'NO', 'NOT', 'BOTH', 'ALL', 'ONLY', 'AND', 'OR', 'THE'})
_TAG_LEAD = (
    ('soak failed', 'Not enough of you stood together:'),
    ('crucible ritual failed', 'Not enough of you held the circle:'),
    ('mirror ritual failed', 'The ritual fails:'),
    ('hard mode unlocked', 'The Unbroken Crucible opens:'),
    ('all 4 echoes lit', 'All four Echo Beacons burn:'),
    ('beacon lit', 'An Echo Beacon burns:'),
    ('fractured balance', 'The balance fractures:'),
)


def _calm_caps(text: str) -> str:
    def one(m):
        w = m.group(0)
        if w in _KEEP_CAPS:
            return w
        return w.lower() if w in _LOWER_CAPS else w.title()
    return _CAPS_RE.sub(one, text)


def plain_callout(text: str) -> str:
    """The words players hear for a raid callout: no bracket tags, no number asides, no shouting."""
    raw = ' '.join(str(text or '').split())
    if not raw.startswith('['):
        return raw
    rest, lead = raw, ''
    while True:
        m = _TAG_RE.match(rest)
        if not m:
            break
        tag = m.group(1).lower()
        if not lead:
            lead = next((words for key, words in _TAG_LEAD if tag.startswith(key)), '')
        rest = rest[m.end():]
    rest = _NUM_ASIDE_RE.sub('', rest)
    rest = _calm_caps(rest).replace('—', '-').replace('–', '-')
    rest = ' '.join(rest.replace(' ,', ',').replace(' !', '!').replace(' .', '.').split())
    if not rest:
        return lead.rstrip(':') + '!' if lead else ''
    if lead:
        return f'{lead} {rest}'
    return rest


def fp_say(daemon, text: str) -> None:
    """Say a raid callout: plain words to players, the raw line to admins (#268)."""
    raw = str(text or '')
    seen = plain_callout(raw)
    if seen and seen != ' '.join(raw.split()) and hasattr(daemon, '_callout'):
        daemon._callout(seen, raw)
    else:
        daemon._say(raw)


# --- #208: the engine caps a creature's max HP at 30,000 (tune_npc; HP replicates as int16). A raid boss designed
# above that is several bars of HP the host holds: min_one_hp keeps it standing at the end of each bar, then sethp
# refills it, as EVENT-2's krayt hide layers do. -------------------------------------------------------------------
HP_LAYER_CAP = 30000


def plan_hp_layers(designed_hp: int) -> tuple[int, int]:
    """(layers, HP per layer) for a boss designed with `designed_hp`: one layer when it fits under the cap."""
    designed = max(1, int(designed_hp))
    n = max(1, math.ceil(designed / HP_LAYER_CAP))
    return n, math.ceil(designed / n)


def _plain_boss_name(name: str) -> str:
    return re.sub(r'\s*\([^)]*\)', '', str(name or '')).strip() or 'The boss'


LEGENDARY_CYCLE_SEC = 9.0
LEGENDARY_MAX_POINTS = 3
LEGENDARY_MAX_PUSH_M = 10.0
LEGENDARY_DEFAULT_DUR_MS = 3200
LEGENDARY_HEAVY_COST_THRESHOLD = 2
LEGENDARY_SHAPES = frozenset({'circle', 'cone', 'ring', 'soak', 'ring_soak', 'teleport'})
LEGENDARY_EFFECTS = frozenset({'damage', 'heal', 'stun', 'push', 'shocked', 'move'})
# SW5e's 3 a day become 3 per encounter attempt: a failed save against a player's power or gadget succeeds instead.
LEGENDARY_RESIST_PER_ATTEMPT = 3


def grant_legendary_resistance(daemon, boss_id, charges: int = LEGENDARY_RESIST_PER_ATTEMPT):
    """RAID-3: fill a boss's Legendary Resistance for this attempt (tune_npc's 11th argument, every other field '-').

    Returns the charges the engine reports, or None from an engine without them (it ignores the argument).
    """
    try:
        res = daemon._sandbox_op('tune_npc', int(boss_id), *(['-'] * 9), int(charges))
    except Exception:
        return None
    if isinstance(res, dict) and 'legendaryResist' in res:
        return int(res['legendaryResist'])
    return None


def validate_push_distance(push_m: float) -> float:
    """Validate an `aoe_resolve push <metres>` distance (`0 < m <= 10.0`)."""
    if isinstance(push_m, bool):
        raise ValueError(f'Invalid push distance {push_m!r}: must be numeric > 0 and <= {LEGENDARY_MAX_PUSH_M}m')
    val = float(push_m)
    if not math.isfinite(val) or val <= 0.0 or val > LEGENDARY_MAX_PUSH_M:
        raise ValueError(f'Invalid push distance {push_m!r}: must be > 0 and <= {LEGENDARY_MAX_PUSH_M}m')
    return val


@dataclass(frozen=True)
class LegendaryAction:
    """Declarative boss legendary action backed by the RAID-3 3-point/9s cadence pool."""

    name: str
    cost: int
    shape: str
    radius: float = 4.0
    arc_deg: float = 360.0
    inner_radius: float = 0.0
    dur_ms: int = LEGENDARY_DEFAULT_DUR_MS
    color_kind: str = 'hazard'
    effect_kind: str = 'damage'
    amount_scale: float = 1.0
    min_soak: int = 1
    strict_multiplayer: bool = False
    push_m: float = 0.0
    key: str = ''
    teleport_after: bool = False
    shocked_sec: float = 0.0

    def __post_init__(self):
        if isinstance(self.cost, bool) or int(self.cost) != self.cost or int(self.cost) not in (1, 2, 3):
            raise ValueError(f'LegendaryAction cost must be 1, 2, or 3 (got {self.cost!r})')
        shape_low = str(self.shape or '').strip().lower()
        if shape_low not in LEGENDARY_SHAPES:
            raise ValueError(f'Unknown LegendaryAction shape {self.shape!r}')
        eff_low = str(self.effect_kind or '').strip().lower()
        if eff_low not in LEGENDARY_EFFECTS:
            raise ValueError(f'Unknown LegendaryAction effect_kind {self.effect_kind!r}')
        color_low = str(self.color_kind or 'hazard').strip().lower()
        rad = float(self.radius)
        if not math.isfinite(rad) or rad <= 0.0:
            raise ValueError(f'LegendaryAction radius must be finite > 0 (got {self.radius!r})')
        arc = float(self.arc_deg)
        if not math.isfinite(arc) or arc <= 0.0 or arc > 360.0:
            raise ValueError(f'LegendaryAction arc_deg must be in (0, 360] (got {self.arc_deg!r})')
        inner = float(self.inner_radius)
        if not math.isfinite(inner) or inner < 0.0:
            raise ValueError(f'LegendaryAction inner_radius must be finite >= 0 (got {self.inner_radius!r})')
        if shape_low in ('ring', 'ring_soak') and inner >= rad:
            raise ValueError(f'Ring inner_radius ({inner}) must be < radius ({rad})')
        if isinstance(self.dur_ms, bool) or int(self.dur_ms) < 250:
            raise ValueError(f'LegendaryAction dur_ms must be >= 250 (got {self.dur_ms!r})')
        amt_scale = float(self.amount_scale)
        if not math.isfinite(amt_scale) or amt_scale < 0.0:
            raise ValueError(f'LegendaryAction amount_scale must be finite >= 0 (got {self.amount_scale!r})')
        if isinstance(self.min_soak, bool) or int(self.min_soak) < 1:
            raise ValueError(f'LegendaryAction min_soak must be >= 1 (got {self.min_soak!r})')
        if eff_low == 'push':
            push_val = validate_push_distance(self.push_m)
        elif self.push_m:
            push_val = validate_push_distance(self.push_m)
        else:
            push_val = 0.0
        ssec = float(self.shocked_sec)
        if not math.isfinite(ssec) or ssec < 0.0:
            raise ValueError(f'LegendaryAction shocked_sec must be finite >= 0 (got {self.shocked_sec!r})')
        object.__setattr__(self, 'cost', int(self.cost))
        object.__setattr__(self, 'shape', shape_low)
        object.__setattr__(self, 'radius', rad)
        object.__setattr__(self, 'arc_deg', arc)
        object.__setattr__(self, 'inner_radius', inner)
        object.__setattr__(self, 'dur_ms', int(self.dur_ms))
        object.__setattr__(self, 'color_kind', color_low)
        object.__setattr__(self, 'effect_kind', eff_low)
        object.__setattr__(self, 'amount_scale', amt_scale)
        object.__setattr__(self, 'min_soak', int(self.min_soak))
        object.__setattr__(self, 'strict_multiplayer', bool(self.strict_multiplayer))
        object.__setattr__(self, 'push_m', push_val)
        object.__setattr__(self, 'key', str(self.key or ''))
        object.__setattr__(self, 'teleport_after', bool(self.teleport_after))
        object.__setattr__(self, 'shocked_sec', ssec)


class RaidTelegraphEngine:
    """Schedules 3D ground telegraphs via `coopsandbox telegraph` and resolves via `aoe_resolve`."""

    def __init__(self, daemon):
        self.daemon = daemon
        self.active: dict[str, dict] = {}
        self._seq = 0

    def next_id(self, prefix: str = 'tg') -> str:
        self._seq += 1
        return f'{prefix}_{self._seq}'

    def has_heavy_telegraph(
        self,
        now: float | None = None,
        *,
        min_cost: int = LEGENDARY_HEAVY_COST_THRESHOLD,
    ) -> bool:
        """Return True while a cost >= min_cost telegraph is active (and not yet due)."""
        thresh = int(min_cost)
        now_f = None if now is None else float(now)
        for rec in self.active.values():
            if int(rec.get('cost') or 1) < thresh:
                continue
            if now_f is not None and now_f + 1e-9 >= float(rec.get('resolve_at') or 0.0):
                continue
            return True
        return False

    def spawn(
        self,
        tid: str,
        shape: str,
        pos,
        radius: float,
        *,
        facing_deg: float = 0.0,
        arc_deg: float = 360.0,
        dur_ms: int = 3200,
        color_kind: str = 'hazard',
        inner_radius: float = 0.0,
        effect_kind: str = 'damage',
        amount: int = 0,
        min_soak: int = 1,
        strict_multiplayer: bool = False,
        on_soak_pass=None,
        on_soak_fail=None,
        on_resolve=None,
        label: str = '',
        now: float | None = None,
        cost: int = 1,
        push_m: float = 0.0,
        shocked_sec: float = 0.0,
    ):
        if isinstance(cost, bool) or int(cost) < 1:
            raise ValueError(f'Telegraph cost must be >= 1 (got {cost!r})')
        eff = str(effect_kind).lower()
        if eff == 'push':
            push_val = validate_push_distance(push_m)
        elif push_m:
            push_val = validate_push_distance(push_m)
        else:
            push_val = 0.0
        px, py, pz = float(pos[0]), float(pos[1]), float(pos[2])
        cur = float(now if now is not None else time.monotonic())
        self.active[tid] = dict(
            id=tid,
            shape=str(shape).lower(),
            x=px,
            y=py,
            z=pz,
            radius=float(radius),
            inner_radius=float(inner_radius),
            facing_deg=float(facing_deg),
            arc_deg=float(arc_deg),
            color_kind=str(color_kind).lower(),
            effect_kind=eff,
            amount=int(amount),
            min_soak=max(1, int(min_soak)),
            strict_multiplayer=bool(strict_multiplayer),
            on_soak_pass=on_soak_pass,
            on_soak_fail=on_soak_fail,
            on_resolve=on_resolve,
            label=str(label or shape),
            cost=int(cost),
            push_m=push_val,
            shocked_sec=max(0.0, float(shocked_sec or 0.0)),   # COND-1; 0 leaves the engine's 6 s default
            resolve_at=cur + max(250, int(dur_ms)) / 1000.0,
        )
        try:
            self.daemon._sandbox_op(
                'telegraph',
                tid,
                str(shape).lower(),
                f'{px:.2f}',
                f'{py:.2f}',
                f'{pz:.2f}',
                f'{float(radius):.2f}',
                f'{float(facing_deg):.1f}',
                f'{float(arc_deg):.1f}',
                int(dur_ms),
                str(color_kind).lower(),
                f'{float(inner_radius):.2f}',
            )
        except Exception:
            pass
        return tid

    def clear(self, tid: str = 'all'):
        if tid == 'all':
            self.active.clear()
        else:
            self.active.pop(tid, None)
        try:
            self.daemon._sandbox_op('telegraph_clear', str(tid))
        except Exception:
            pass

    def clear_all(self):
        self.clear('all')

    def tick(self, now: float, clients=None):
        due = [rec for rec in self.active.values() if float(now) >= float(rec['resolve_at'])]
        for rec in due:
            tid = rec['id']
            self.active.pop(tid, None)
            try:
                self.daemon._sandbox_op('telegraph_clear', tid)
            except Exception:
                pass
            if rec['shape'] == 'soak':
                try:
                    probe = self.daemon._sandbox_op(
                        'aoe_resolve',
                        'soak',
                        f"{rec['x']:.2f}",
                        f"{rec['y']:.2f}",
                        f"{rec['z']:.2f}",
                        f"{rec['radius']:.2f}",
                        f"{rec['facing_deg']:.1f}",
                        f"{rec['arc_deg']:.1f}",
                        0,
                        'heal',
                        f"{rec['inner_radius']:.2f}",
                    )
                except Exception:
                    probe = {}
                inside = list((probe or {}).get('inside') or ())
                inside_count = int((probe or {}).get('inside_count') or len(inside))
                n_clients = max(1, len(clients or ()))
                req = int(rec['min_soak']) if rec['strict_multiplayer'] else min(int(rec['min_soak']), n_clients)
                if inside_count >= req:
                    if rec['amount'] > 0:
                        try:
                            self.daemon._sandbox_op(
                                'aoe_resolve',
                                'circle',
                                f"{rec['x']:.2f}",
                                f"{rec['y']:.2f}",
                                f"{rec['z']:.2f}",
                                f"{rec['radius']:.2f}",
                                '0.0',
                                '360.0',
                                int(rec['amount']),
                                'heal',
                                '0.0',
                            )
                        except Exception:
                            pass
                    cb = rec.get('on_soak_pass')
                    if callable(cb):
                        cb(inside, inside_count)
                else:
                    cb_fail = rec.get('on_soak_fail')
                    if callable(cb_fail):
                        cb_fail(inside_count, req)
                continue

            resolve_args = [
                'aoe_resolve',
                rec['shape'],
                f"{rec['x']:.2f}",
                f"{rec['y']:.2f}",
                f"{rec['z']:.2f}",
                f"{rec['radius']:.2f}",
                f"{rec['facing_deg']:.1f}",
                f"{rec['arc_deg']:.1f}",
                int(rec['amount']),
                rec['effect_kind'],
                f"{rec['inner_radius']:.2f}",
            ]
            if rec['effect_kind'] == 'push':
                resolve_args.append(f"{float(rec.get('push_m') or 0.0):.2f}")
            elif rec['effect_kind'] == 'shocked' and float(rec.get('shocked_sec') or 0.0) > 0.0:
                resolve_args.append(f"{float(rec['shocked_sec']):.1f}")   # COND-1: the condition's seconds
            try:
                res = self.daemon._sandbox_op(*resolve_args)
            except Exception:
                res = {}
            hits = list((res or {}).get('hit') or ())
            if hits and rec['amount'] > 0 and rec['effect_kind'] in ('damage', 'stun'):
                fp_say(self.daemon, 
                    f"[TELEGRAPH] {rec['label']} struck {', '.join(str(x) for x in hits)} for {rec['amount']} dmg!"
                )
            cb_res = rec.get('on_resolve')
            if callable(cb_res):
                cb_res(res, hits)


class LegendaryCadence:
    """SW5e 3-point/9s boss legendary-action cadence scheduler.

    - Pool refills to `max_points` (3) at each 9s cycle start.
    - Opportunities per cycle = min(max_points, engaged_players), spaced evenly
      (9.0s solo, 4.5s duo, 3.0s for 3+ players).
    - Zero engaged players is a strict no-op.
    - Enforces the overlap rule: a cost-2 or cost-3 action never starts while
      another cost >= 2 telegraph is still live.
    """

    def __init__(
        self,
        actions,
        *,
        max_points: int = LEGENDARY_MAX_POINTS,
        cycle_sec: float = LEGENDARY_CYCLE_SEC,
        telegraphs: RaidTelegraphEngine | None = None,
        initial_delay: float = 0.0,
    ):
        acts = tuple(actions or ())
        if not acts:
            raise ValueError('LegendaryCadence requires at least one LegendaryAction')
        for act in acts:
            if not isinstance(act, LegendaryAction):
                raise TypeError(f'Expected LegendaryAction, got {type(act).__name__}')
        cyc = float(cycle_sec)
        if not math.isfinite(cyc) or cyc <= 0.0:
            raise ValueError(f'LegendaryCadence cycle_sec must be > 0 (got {cycle_sec!r})')
        self.actions: tuple[LegendaryAction, ...] = acts
        self.max_points: int = max(1, int(max_points))
        self.cycle_sec: float = cyc
        self.telegraphs: RaidTelegraphEngine | None = telegraphs
        self.initial_delay: float = max(0.0, float(initial_delay))
        self.points: int = self.max_points
        self._cycle_start: float | None = None
        self._cycle_idx: int = -1
        self._last_slot_idx: int = -1
        self._slots_used_in_cycle: int = 0
        self._cursor: int = 0
        self._heavy_until: float = 0.0
        self.last_action: LegendaryAction | None = None
        self.total_fired: int = 0
        self.reset(initial_delay=self.initial_delay)

    def reset(self, *, now: float | None = None, initial_delay: float | None = None):
        """Reset pool and cursor cleanly for a new pull or encounter reset."""
        if initial_delay is not None:
            self.initial_delay = max(0.0, float(initial_delay))
        self.points = self.max_points
        self._cycle_start = None if now is None else (float(now) + self.initial_delay)
        self._cycle_idx = -1
        self._last_slot_idx = -1
        self._slots_used_in_cycle = 0
        self._cursor = 0
        self._heavy_until = 0.0
        self.last_action = None
        self.total_fired = 0

    def opportunities_for(self, engaged_players: int) -> int:
        n = int(engaged_players)
        if n <= 0:
            return 0
        return min(self.max_points, n)

    def format_log(self, boss_name: str, action: LegendaryAction) -> str:
        return f'[LEGENDARY] {boss_name} uses {action.name} (cost {action.cost}, {self.points}/{self.max_points} pts left)'

    def tick(
        self,
        now: float,
        engaged_players: int,
        *,
        heavy_live: bool | None = None,
        predicate=None,
    ) -> LegendaryAction | None:
        now_f = float(now)
        opps = self.opportunities_for(engaged_players)
        if opps <= 0:
            return None
        if self._cycle_start is None:
            self._cycle_start = now_f + self.initial_delay
        if now_f + 1e-9 < self._cycle_start:
            return None

        elapsed = max(0.0, now_f - self._cycle_start)
        cycle_idx = int((elapsed + 1e-9) // self.cycle_sec)
        if cycle_idx > self._cycle_idx:
            self._cycle_idx = cycle_idx
            self.points = self.max_points
            self._last_slot_idx = -1
            self._slots_used_in_cycle = 0

        in_cycle = max(0.0, elapsed - cycle_idx * self.cycle_sec)
        slot_sec = self.cycle_sec / float(opps)
        slot_idx = min(opps - 1, int((in_cycle + 1e-9) // slot_sec))
        if self._slots_used_in_cycle >= opps or slot_idx <= self._last_slot_idx:
            return None

        if heavy_live is not None:
            is_heavy_live = bool(heavy_live)
        elif self.telegraphs is not None:
            is_heavy_live = self.telegraphs.has_heavy_telegraph(now_f)
        else:
            is_heavy_live = (now_f + 1e-9 < self._heavy_until)

        blocked_by_overlap = False
        n_acts = len(self.actions)
        for offset in range(n_acts):
            idx = (self._cursor + offset) % n_acts
            act = self.actions[idx]
            if predicate is not None and not predicate(act):
                continue
            if act.cost > self.points:
                continue
            if act.cost >= LEGENDARY_HEAVY_COST_THRESHOLD and is_heavy_live:
                blocked_by_overlap = True
                continue
            self.points -= act.cost
            if idx == self._cursor:
                self._cursor = (self._cursor + 1) % n_acts
            self._last_slot_idx = slot_idx
            self._slots_used_in_cycle += 1
            if act.cost >= LEGENDARY_HEAVY_COST_THRESHOLD:
                self._heavy_until = max(self._heavy_until, now_f + act.dur_ms / 1000.0)
            self.last_action = act
            self.total_fired += 1
            return act

        if blocked_by_overlap:
            return None
        self._last_slot_idx = slot_idx
        return None


# Declarative RAID-3 action tables shared across raid encounter managers (and ready for Phase 2 world/holodeck hooks).
STAR_FORGE_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Dark Nova', cost=1, shape='circle', radius=4.2, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='nova'),
    LegendaryAction(name='Sith Saber Cleave', cost=2, shape='cone', radius=8.0, arc_deg=95.0, dur_ms=3000, color_kind='hazard', effect_kind='damage', key='cleave'),
    LegendaryAction(name='Star Forge Outer Surge', cost=3, shape='ring_soak', radius=14.0, inner_radius=4.5, dur_ms=3600, color_kind='hazard', effect_kind='damage', min_soak=2, strict_multiplayer=True, key='surge'),
)

RAVAGER_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Drain Life Nova', cost=1, shape='circle', radius=4.5, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='drain'),
    LegendaryAction(name='Void Breach Anchor', cost=3, shape='soak', radius=3.0, dur_ms=3800, color_kind='soak', effect_kind='heal', min_soak=2, strict_multiplayer=True, key='soak'),
    LegendaryAction(name='Ravager Force Repulse', cost=2, shape='ring', radius=15.0, inner_radius=4.0, dur_ms=3400, color_kind='hazard', effect_kind='damage', key='ring'),
)

SION_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name="Sion's Pain Slam", cost=2, shape='cone', radius=7.5, arc_deg=110.0, dur_ms=2800, color_kind='hazard', effect_kind='damage', key='sion_slam'),
)

TRAYA_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Telekinetic Saber Storm', cost=1, shape='circle', radius=4.2, dur_ms=3000, color_kind='hazard', effect_kind='damage', key='traya_sabers'),
    LegendaryAction(name='Malachor Echo Seal', cost=3, shape='soak', radius=3.0, dur_ms=3800, color_kind='soak', effect_kind='heal', min_soak=2, strict_multiplayer=True, key='traya_soak'),
)

TWIN_REVAN_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name="Darth Revan's Dark Storm", cost=1, shape='circle', radius=4.0, dur_ms=3000, color_kind='hazard', effect_kind='damage', key='twin_dark'),
    LegendaryAction(name='Blinding Light Surge', cost=3, shape='ring_soak', radius=14.0, inner_radius=4.2, dur_ms=3400, color_kind='hazard', effect_kind='damage', min_soak=2, strict_multiplayer=True, key='twin_light'),
)

REVAN_REBORN_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Revan Force Storm', cost=1, shape='circle', radius=4.4, dur_ms=2800, color_kind='hazard', effect_kind='damage', key='reb_storm'),
    LegendaryAction(name='Reborn Saber Arc', cost=2, shape='cone', radius=8.5, arc_deg=100.0, dur_ms=2800, color_kind='hazard', effect_kind='damage', key='reb_arc'),
    LegendaryAction(name='Unity Crucible', cost=3, shape='soak', radius=3.0, dur_ms=3400, color_kind='soak', effect_kind='heal', min_soak=2, strict_multiplayer=True, key='reb_soak'),
)

DEFAULT_WORLD_BOSS_LEGENDARY: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Sweep Strike', cost=1, shape='circle', radius=3.5, dur_ms=3000, color_kind='hazard', effect_kind='damage', key='wb_sweep'),
    LegendaryAction(name='Sweeping Cleave', cost=2, shape='cone', radius=6.5, arc_deg=90.0, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='wb_cleave'),
    LegendaryAction(name='Shockwave Ring', cost=2, shape='ring', radius=10.0, inner_radius=3.5, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='wb_ring'),
)

WORLD_BOSS_LEGENDARY: dict[str, tuple[LegendaryAction, ...]] = {
    'tat_m18aa': (
        LegendaryAction(name='Tail Attack', cost=1, shape='circle', radius=3.0, dur_ms=3000, color_kind='hazard', effect_kind='damage', key='krayt_tail'),
        LegendaryAction(name='Swat Away', cost=2, shape='cone', radius=6.0, arc_deg=90.0, dur_ms=3200, color_kind='hazard', effect_kind='push', push_m=4.5, key='krayt_swat'),
        LegendaryAction(name='Sand Swimmer', cost=2, shape='ring', radius=4.5, inner_radius=1.8, dur_ms=3200, color_kind='hazard', effect_kind='damage', teleport_after=True, key='krayt_swim'),
    ),
}

REVAN_APEX_SW5E_LEGENDARY: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Attack', cost=1, shape='circle', radius=2.0, dur_ms=2800, color_kind='hazard', effect_kind='damage', key='rev_attack'),
    LegendaryAction(name='Dark Lightning', cost=2, shape='cone', radius=8.0, arc_deg=30.0, dur_ms=3200, color_kind='hazard', effect_kind='shocked', shocked_sec=6.0, key='rev_lightning'),
    LegendaryAction(name='Teleport', cost=2, shape='teleport', radius=2.5, dur_ms=3200, color_kind='warn', effect_kind='move', teleport_after=True, key='rev_teleport'),
)

HOLODECK_LEGENDARY_ACTIONS: tuple[LegendaryAction, ...] = (
    LegendaryAction(name='Holo Dark Nova', cost=1, shape='circle', radius=4.0, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='holo_nova'),
    LegendaryAction(name='Holo Saber Cleave', cost=2, shape='cone', radius=7.5, arc_deg=95.0, dur_ms=3200, color_kind='hazard', effect_kind='damage', key='holo_cleave'),
    LegendaryAction(name='Holo Outer Surge', cost=3, shape='ring', radius=13.0, inner_radius=4.2, dur_ms=3400, color_kind='hazard', effect_kind='damage', key='holo_ring'),
)


class FlashpointEncounterManager:
    """Orchestrates the 3-stage Enclave Siege Flashpoint on a dedicated `flashpoint` shard."""

    WIPE_RESET_DELAY_SEC = 1.0  # Must stay < 3.0s medbay-evac delay in sandbox_server.py
    RESET_COOLDOWN_SEC = 10.0
    EMPTY_RESET_DELAY_SEC = 15.0

    STAGE_TITLES = {
        1: 'Stage 1/3: Perimeter Minefield',
        2: 'Stage 2/3: Defense Matrix',
        3: 'Stage 3/3: Archon Vaelor',
        4: 'Flashpoint Cleared!',
    }
    STAGE_DETAILS = {
        1: 'Slice Console or defeat Sith guards',
        2: 'Override Droid IFF & defeat Overseer',
        3: 'Use 2P Force Combo to break Ward!',
        4: 'Cleared - use Extraction Shuttle',
    }

    def __init__(self, daemon):
        self.daemon = daemon
        self.stage = 0
        self.mine_console_id = None
        self.mine_prop_id = None
        self.turret_console_id = None
        self.extraction_shuttle_id = None
        self.stage1_guards = []
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.boss_id = None
        self.droids_flipped = False
        self.clears = 0
        self.wipe_resets = 0
        self._raid_engaged = False
        self._wipe_detected_at = 0.0
        self._empty_since = 0.0
        self._last_reset_at = None
        self.term_positions = {}
        self.telegraphs = RaidTelegraphEngine(daemon)

    def _base(self):
        return self.daemon.districts.get('hub_plaza') or (0.0, 0.0, 0.0)

    def _despawn_entity(self, obj_id):
        if not obj_id:
            return
        try:
            self.daemon._sandbox_op('remove_object', int(obj_id))
        except Exception:
            try:
                self.daemon._sandbox_op('kill', int(obj_id))
            except Exception:
                pass

    def _remove_prop(self, obj_id):
        self._despawn_entity(obj_id)

    def _cleanup_all_encounter_entities(self):
        self.telegraphs.clear_all()
        ids = [
            self.mine_console_id,
            self.mine_prop_id,
            self.turret_console_id,
            self.extraction_shuttle_id,
            self.stage2_overseer_id,
            self.boss_id,
            (self.daemon.boss or {}).get('id'),
        ]
        ids.extend(self.stage1_guards)
        ids.extend(self.stage2_droids)
        seen = set()
        for oid in ids:
            if not oid:
                continue
            ival = int(oid)
            if ival in seen:
                continue
            seen.add(ival)
            self._despawn_entity(ival)
        self.mine_console_id = None
        self.mine_prop_id = None
        self.turret_console_id = None
        self.extraction_shuttle_id = None
        self.stage1_guards = []
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.boss_id = None
        self.droids_flipped = False
        self.term_positions.clear()
        self.daemon.boss = None

    def reset_encounter(self, *, reason: str = 'manual', actor: str = '', now: float | None = None) -> dict:
        now_val = time.monotonic() if now is None else float(now)
        if reason == 'manual' and self.stage < 4 and self._last_reset_at is not None:
            elapsed = now_val - float(self._last_reset_at)
            if elapsed < self.RESET_COOLDOWN_SEC:
                return dict(
                    ok=False,
                    stage=self.stage,
                    reason=reason,
                    retry_in_sec=round(self.RESET_COOLDOWN_SEC - elapsed, 1),
                    wipe_resets=self.wipe_resets,
                )
        self._cleanup_all_encounter_entities()
        self._raid_engaged = False
        self._wipe_detected_at = 0.0
        self._empty_since = 0.0
        self._last_reset_at = now_val
        if reason == 'wipe':
            self.wipe_resets += 1
        self.start()
        if reason == 'wipe':
            fp_say(self.daemon, '[RAID WIPE] All heroes fell — encounter & bosses reset to Stage 1!')
        elif reason == 'empty':
            fp_say(self.daemon, '[RAID RESET] Empty raid instance reset cleanly to Stage 1.')
        else:
            who = f' by {actor}' if actor else ''
            fp_say(self.daemon, f'[RAID RESET] Encounter reset cleanly{who} — Stage 1 ready!')
        return dict(ok=True, stage=self.stage, reason=reason, wipe_resets=self.wipe_resets)

    @staticmethod
    def _client_info(c):
        g = (c or {}).get('guest') or {}
        gid = int(g.get('id') or (c or {}).get('id') or 0)
        gname = str(g.get('name') or (c or {}).get('name') or '')
        return g, gid, gname

    def _is_guest_downed(self, client_entry, by_id: dict) -> bool:
        g, gid, gname = self._client_info(client_entry)
        obj = (by_id or {}).get(gid) if gid else None
        downed_map = getattr(self.daemon, '_downed_players', {}) or {}
        return bool(int(g.get('hp') or 0) <= 0 or (obj and obj.get('dead')) or (gname and gname in downed_map))

    # --- #208: host-held HP layers ---

    def _tune_layered_boss(self, bid, tpl, target_hp, pcount, *, target_level=None) -> int:
        """Tune a raid boss to `target_hp`; above the engine cap the host holds it as layers. Returns one layer's HP."""
        n, layer_hp = plan_hp_layers(target_hp)
        kw = dict(tier='raid_boss', hp_override=layer_hp, player_count=pcount)
        if target_level is not None:
            kw['target_level'] = target_level
        tuned = self.daemon._tune_npc_combat_ai(bid, tpl, **kw)
        maxhp = int(tuned) if (tuned and int(tuned) > 0) else min(int(layer_hp), HP_LAYER_CAP)
        self.hp_layers = None
        if n > 1:
            try:
                res = self.daemon._sandbox_op('min_one_hp', int(bid), 1)
            except RuntimeError:
                res = None
            if isinstance(res, dict) and 'min_one_hp' in res:
                self.hp_layers = dict(boss_id=int(bid), total=n, left=n, layer_hp=maxhp)
            else:
                # An engine older than min_one_hp (498e787) answers without it: one bar at the cap, as before #208.
                kw['hp_override'] = min(int(target_hp), HP_LAYER_CAP)
                tuned = self.daemon._tune_npc_combat_ai(bid, tpl, **kw)
                maxhp = int(tuned) if (tuned and int(tuned) > 0) else kw['hp_override']
        grant_legendary_resistance(self.daemon, bid)   # RAID-3: each attempt respawns the boss, so a wipe refills them
        return maxhp

    def _hp_layer_state(self, bid):
        lay = getattr(self, 'hp_layers', None)
        if isinstance(lay, dict) and bid is not None and int(lay.get('boss_id') or 0) == int(bid):
            return lay
        return None

    def _boss_total_hp(self, bid, maxhp: int) -> int:
        lay = self._hp_layer_state(bid)
        return int(maxhp) * int(lay['total']) if lay else int(maxhp)

    def _effective_hp(self, bid, hp: int, mhp: int) -> tuple[int, int]:
        """(HP left, max HP) across every layer, for phase thresholds."""
        lay = self._hp_layer_state(bid)
        if not lay:
            return int(hp), int(mhp)
        per = int(lay['layer_hp'])
        return (int(lay['left']) - 1) * per + max(0, min(per, int(hp))), int(lay['total']) * per

    def _advance_hp_layer(self, bid, bobj: dict, hp: int) -> int:
        """At the end of a layer, refill the boss for the next one; on the last, let it fall."""
        lay = self._hp_layer_state(bid)
        if not lay or int(lay['left']) <= 1 or int(hp) > 1:
            return int(hp)
        lay['left'] = int(lay['left']) - 1
        per = int(lay['layer_hp'])
        try:
            self.daemon._sandbox_op('sethp', int(bid), per)
            if lay['left'] == 1:
                self.daemon._sandbox_op('min_one_hp', int(bid), 0)
        except RuntimeError:
            pass
        bobj['hp'] = per
        boss = self.daemon.boss or {}
        if boss.get('ward_active'):
            boss['ward_hp_floor'] = per
            boss['ward_last_hp'] = per
        name = boss.get('name') or 'The boss'
        left = int(lay['left'])
        more = (' This time it can fall.' if left == 1 else ' It will rise once more.' if left == 2
                else f' It will rise {left - 1} more times.')
        seen = f'{_plain_boss_name(name)} falls to one knee, then rises again!{more}'
        admin = f"[RAID LAYER] {name}: a layer broke, {left} of {lay['total']} left ({per} HP each)."
        if hasattr(self.daemon, '_callout'):
            self.daemon._callout(seen, admin)
        else:
            fp_say(self.daemon, seen)
        return per

    def _check_party_wipe(self, by_id: dict, clients: list, now: float) -> bool:
        if self.stage not in (1, 2, 3):
            return False
        if clients:
            self._empty_since = 0.0
            alive_count = sum(1 for c in clients if not self._is_guest_downed(c, by_id))
            if alive_count > 0:
                self._wipe_detected_at = 0.0
                self._raid_engaged = True
                return False
            if self._raid_engaged:
                if self._wipe_detected_at <= 0.0:
                    self._wipe_detected_at = float(now)
                cd_ok = (self._last_reset_at is None) or ((float(now) - float(self._last_reset_at)) >= self.RESET_COOLDOWN_SEC)
                if (float(now) - self._wipe_detected_at) >= self.WIPE_RESET_DELAY_SEC and cd_ok:
                    self.reset_encounter(reason='wipe', now=now)
                    return True
        else:
            self._wipe_detected_at = 0.0
            if self._raid_engaged and self.stage in (2, 3):
                if self._empty_since <= 0.0:
                    self._empty_since = float(now)
                if (float(now) - self._empty_since) >= self.EMPTY_RESET_DELAY_SEC:
                    self.reset_encounter(reason='empty', now=now)
                    return True
        return False

    def _spawn_term(self, appearance: int, tag: str, role: str, pos, name: str):
        safe = self.daemon._safe_point(pos, clearance=0.75)
        self.term_positions[role] = safe
        try:
            res = self.daemon._sandbox_op(
                'spawn_placeable',
                int(appearance),
                tag,
                role,
                f'{float(safe[0]):.2f}',
                f'{float(safe[1]):.2f}',
                f'{float(safe[2]):.2f}',
                '0.0',
                name,
            )
            return int(res.get('id') or 0) or None
        except Exception:
            return None

    def current_objective(self) -> tuple[str, str]:
        title = self.STAGE_TITLES.get(self.stage, 'Flashpoint: Enclave Siege')
        detail = self.STAGE_DETAILS.get(self.stage, '')
        return title, detail

    def start(self):
        self.stage = 1
        self._start_stage1()
        return self.stage

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_slicing_console', 'fp_slice',
            (base[0] + 2.6, base[1] + 1.8, base[2]),
            'Rakatan Slicing Console',
        )
        self.mine_prop_id = self._spawn_term(
            147, 'mmo_volatile_mine', 'fp_mine',
            (base[0] + 5.2, base[1] + 0.0, base[2]),
            'Volatile Perimeter Mine',
        )
        for idx in range(2):
            off_y = -1.3 if idx == 0 else 1.3
            pos = self.daemon._safe_point((base[0] + 5.8, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('g_sithtroop01', 'g_darkjedi01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage1_guards.append(int(res[0]))
        fp_say(self.daemon, '[FLASHPOINT 1/3] Perimeter Minefield armed - slice the Rakatan Console or defeat the Sith guards!')

    def _detonate_stage1_mines(self, actor_name: str):
        if self.stage != 1:
            return
        for oid in (self.mine_prop_id, *self.stage1_guards):
            if oid:
                try:
                    self.daemon._sandbox_op('vfx', 4004, int(oid))
                except Exception:
                    pass
        for gid in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('kill', int(gid))
            except Exception:
                pass
        self._remove_prop(self.mine_prop_id)
        self._remove_prop(self.mine_console_id)
        self.mine_prop_id = None
        self.mine_console_id = None
        fp_say(self.daemon, f'[FLASHPOINT] {actor_name} overloaded the Perimeter Mines - Sith guards vaporized (+250 XP, +150 cr)!')
        self._reward_all_shard_players(250, 150)
        self._start_stage2()

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.droids_flipped = False
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            122, 'mmo_turret_console', 'fp_turret',
            (base[0] + 3.2, base[1] - 2.0, base[2]),
            'Rakatan Defense Matrix',
        )
        for idx in range(2):
            off_y = -1.6 if idx == 0 else 1.6
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('g_assaultdroid01', 'g_combatdroid01', 'g_sithtroop01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage2_droids.append(int(res[0]))
        ov_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.85)
        ov_res = self.daemon._spawn_hostile_creature(
            ('g_darkjedi02', 'g_darkjedi01', 'g_darkjedi005'),
            ov_pos,
            tier='champion',
        )
        if ov_res:
            self.stage2_overseer_id = int(ov_res[0])
        fp_say(self.daemon, '[FLASHPOINT 2/3] Defense Matrix active - override Droid IFF at the console & defeat the Sith Security Overseer!')

    def _override_stage2_droids(self, actor_name: str):
        if self.stage != 2:
            return
        self.droids_flipped = True
        flipped = 0
        for did in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('set_faction', int(did), 2)  # Faction::Friendly1
                self.daemon._sandbox_op('vfx', 1011, int(did))
                flipped += 1
            except Exception:
                pass
        if self.stage2_overseer_id:
            self.daemon._send_npc_bark(
                self.stage2_overseer_id,
                'g_darkjedi02',
                tier='champion',
                custom_text='The droids turned! Destroy them!',
                sound_entry=11,
                style=0,
                duration=4.0,
            )
            self.daemon._apply_npc_damage(self.stage2_overseer_id, 180)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        fp_say(self.daemon, f'[FLASHPOINT] {actor_name} overrode Defense Matrix IFF ({flipped} Assault Droids now allied)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        boss_pos = self.daemon._safe_point((base[0] + 6.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_rakatboss', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=max(1, len(self.daemon._active_guest_names)),
        )
        if res:
            cid, tpl, mhp = res
            self.boss_id = int(cid)
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            maxhp = max(600, int(mhp))
            self.daemon.boss = dict(
                name='Archon Vaelor',
                tpl=tpl,
                add_tpl='g_assaultdroid01',
                xp=1000,
                credits=750,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=max(1, len(self.daemon._active_guest_names)),
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='My Rakatan Force Ward is absolute - strike together or fall!',
                sound_entry=11,
                style=2,
                duration=4.5,
            )
            fp_say(self.daemon, 
                f'[FLASHPOINT BOSS] Archon Vaelor ({tpl}) emerged with a Force Ward (80% DR) - shatter it with a 2-Player Force Combo!'
            )

    def _finish_operation(
        self,
        clients,
        *,
        xp: int,
        credits: int,
        loot_items: tuple = (),
        announcement: str = '',
        is_raid: bool = False,
        revan_echo: str | None = None,
        encounter_key: str = 'fp_enclave',
    ):
        if self.stage >= 4:
            return
        self.stage = 4
        self.clears += 1
        self.telegraphs.clear_all()
        base = self._base()
        if self.daemon.boss:
            self.daemon.boss['id'] = None
            self.daemon.boss['ward_active'] = False
            self.daemon.boss['dead_until'] = 1e12
        self.daemon.boss_kills += 1
        echo_names = []
        last_reward = None
        for c in (clients or ()):
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            if admission.held(self.daemon, gname) or admission.service_blocked(self.daemon, gname):
                continue
            self.daemon._grant_xp_and_credits(c, xp, credits)
            prec = self.daemon._ensure_player(gname, mark_dirty=True)
            prec['flashpoint_clears'] = int(prec.get('flashpoint_clears') or 0) + 1
            if is_raid:
                prec['raid_clears'] = int(prec.get('raid_clears') or 0) + 1
            last_reward = raids_mod.award_raid_rewards(self.daemon, c, gname, encounter_key)
            if revan_echo and hasattr(self.daemon, 'grant_revan_echo'):
                if self.daemon.grant_revan_echo(gname, revan_echo):
                    echo_names.append(gname)
        try:
            self.daemon.sync_vault_snapshots()
        except Exception:
            self.daemon._save_players()
        if self.extraction_shuttle_id is None:
            self.extraction_shuttle_id = self._spawn_term(
                103, 'mmo_shuttle_term', 'shuttle_term',
                (base[0] + 2.2, base[1] + 0.0, base[2]),
                'Extraction Shuttle Terminal',
            )
        extra = f" [REVAN ECHO '{revan_echo}' unlocked for {', '.join(echo_names)}!]" if echo_names else ''
        loot_tag = f" [Title: {last_reward['title']} | Trophy: {last_reward['trophy']}]" if last_reward else ''
        fp_say(self.daemon, announcement + loot_tag + extra)

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=1000,
            credits=750,
            announcement='[FLASHPOINT CLEARED!] Archon Vaelor defeated! Use the Extraction Shuttle!',
            is_raid=False,
            encounter_key='fp_enclave',
        )

    def _reward_all_shard_players(self, xp: int, credits: int):
        try:
            net = self.daemon.host.state('netstatus')
            clients = (net or {}).get('clients') or ()
        except Exception:
            clients = ()
        eligible = []
        for c in clients:
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            if admission.held(self.daemon, gname) or admission.service_blocked(self.daemon, gname):
                continue
            eligible.append(c)
            self.daemon._grant_xp_and_credits(c, xp, credits)
        if eligible:
            self.daemon.sync_vault_snapshots()

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in ('fp_slice', 'fp_mine') and self.stage == 1:
            spec = {
                'button': 'Perimeter Mine',
                'title': 'PERIMETER MINE MATRIX',
                'text': 'Sith Perimeter Guards hold the breach beside unstable Rakatan ordnance.\n\nDetonate remotely?',
                'rows': [
                    '1. Slice & Detonate Perimeter Mines (250 XP)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._detonate_stage1_mines(pname),
                    lambda: None,
                ],
            )
            return True

        if role == 'fp_turret' and self.stage == 2:
            spec = {
                'button': 'Defense Matrix',
                'title': 'DEFENSE MATRIX IFF',
                'text': 'Rakatan Assault Droids run legacy friend-or-foe keys.\n\nRewrite IFF to Allied?',
                'rows': [
                    '1. Override Droid IFF -> Allied Squad',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._override_stage2_droids(pname),
                    lambda: None,
                ],
            )
            return True
        return False

    def _is_lv50_mode(self) -> bool:
        return str(getattr(getattr(self.daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1').lower() in ('combined', 'k2')

    def _player_positions(self, clients: list, by_id: dict) -> list[tuple[str, tuple[float, float, float]]]:
        pts = []
        for c in (clients or ()):
            g = c.get('guest') or {}
            gid = int(g.get('id') or c.get('id') or 0)
            gname = str(g.get('name') or c.get('name') or 'Hero')
            obj = by_id.get(gid) or {}
            if obj.get('dead'):
                continue
            pos = obj.get('position') or g.get('position')
            if isinstance(pos, (list, tuple)) and len(pos) >= 3:
                pts.append((gname, (float(pos[0]), float(pos[1]), float(pos[2]))))
        return pts

    @staticmethod
    def _aim_deg(src_pos, dst_pos) -> float:
        return math.degrees(math.atan2(float(dst_pos[1]) - float(src_pos[1]), float(dst_pos[0]) - float(src_pos[0])))

    def _soak_shatter_callback(self, boss_label: str):
        def _on_pass(inside, _cnt):
            if self.daemon.boss:
                self.daemon.boss['ward_active'] = False
                self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 12.0
                self.daemon.wards_shattered += 1
            fp_say(self.daemon, 
                f"[SOAK COMPLETE!] {', '.join(inside)} stood together — {boss_label}'s Force Ward is SHATTERED for 12s (+healing surge)!"
            )
        return _on_pass

    def _soak_punish_callback(self, boss_label: str, bx: float, by: float, bz: float, dmg: int, boss_heal: int):
        def _on_fail(inside_cnt, req_cnt):
            try:
                self.daemon._sandbox_op(
                    'aoe_resolve', 'circle',
                    f'{bx:.2f}', f'{by:.2f}', f'{bz:.2f}', '40.0', '0.0', '360.0',
                    int(dmg), 'damage', '0.0',
                )
            except Exception:
                pass
            if self.boss_id and boss_heal > 0:
                try:
                    self.daemon._sandbox_op('tune_npc', int(self.boss_id), f'+{int(boss_heal)}', '-', '-', '-', '-')
                except Exception:
                    pass
            fp_say(self.daemon, 
                f"[SOAK FAILED ({inside_cnt}/{req_cnt})!] {boss_label} unleashed a Raid Shatter Nova ({dmg} dmg)!"
            )
        return _on_fail

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        self.telegraphs.tick(now, clients)
        if self.stage == 1:
            alive = [
                gid for gid in self.stage1_guards
                if gid in by_id and not (by_id[gid] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_prop_id)
                self._remove_prop(self.mine_console_id)
                self.mine_prop_id = None
                self.mine_console_id = None
                self._reward_all_shard_players(250, 150)
                self._start_stage2()
        elif self.stage == 2:
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(400, 250)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and (bobj is None or bobj.get('dead')):
                self._finish_flashpoint(clients)
            elif bobj is not None and self.daemon.boss:
                hp = self._advance_hp_layer(bid, bobj, int(bobj.get('hp') or 0))
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                self.daemon.boss['maxhp'] = mhp
                if self.daemon.boss.get('ward_active'):
                    prev_hp = int(self.daemon.boss.get('ward_last_hp') or self.daemon.boss.get('ward_hp_floor') or hp)
                    if hp < prev_hp:
                        allowed = max(1, int(round((prev_hp - hp) * 0.20)))
                        mitigated = max(1, prev_hp - allowed)
                        if mitigated > hp:
                            self.daemon._clamp_boss_ward_hp(bid, mitigated)
                            hp = mitigated
                    self.daemon.boss['ward_last_hp'] = hp


class LeviathanRaidEncounterManager(FlashpointEncounterManager):
    """Orchestrates the 3-stage Interdictor Leviathan Raid (`raid_leviathan` -> `lev_m40ac`)."""

    STAGE_TITLES = {
        1: 'Raid 1/3: Detention Hangar',
        2: 'Raid 2/3: Saul Karath Bridge',
        3: 'Raid 3/3: Darth Malak',
        4: 'Leviathan Raid Cleared!',
    }
    STAGE_DETAILS = {
        1: 'Slice Hangar Console or clear Sith Guards',
        2: 'Flip War Droid IFF & defeat Saul Karath',
        3: 'Break Malak Ward: Combo or Grenade!',
        4: 'Leviathan cleared - use Shuttle',
    }

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_lev_console', 'fp_lev_slice',
            (base[0] + 2.6, base[1] + 1.8, base[2]),
            'Detention Security Console',
        )
        self.mine_prop_id = self._spawn_term(
            147, 'mmo_lev_charge', 'fp_lev_charge',
            (base[0] + 5.2, base[1] + 0.0, base[2]),
            'Volatile Hangar Charge',
        )
        for idx in range(3):
            off_y = (-1.6, 0.0, 1.6)[idx]
            pos = self.daemon._safe_point((base[0] + 5.8, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('lev40_sithtroopa', 'g_sithcomm02', 'g_sithtroop01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage1_guards.append(int(res[0]))
        fp_say(self.daemon, '[LEVIATHAN RAID 1/3] Detention Hangar locked down — slice the Security Console or defeat the Sith Marines!')

    def _detonate_stage1_mines(self, actor_name: str):
        if self.stage != 1:
            return
        for oid in (self.mine_prop_id, *self.stage1_guards):
            if oid:
                try:
                    self.daemon._sandbox_op('vfx', 4004, int(oid))
                except Exception:
                    pass
        for gid in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('kill', int(gid))
            except Exception:
                pass
        self._remove_prop(self.mine_prop_id)
        self._remove_prop(self.mine_console_id)
        self.mine_prop_id = None
        self.mine_console_id = None
        fp_say(self.daemon, f'[LEVIATHAN] {actor_name} overloaded the Hangar Charge — Sith Detention squad eliminated (+350 XP, +200 cr)!')
        self._reward_all_shard_players(350, 200)
        self._start_stage2()

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.droids_flipped = False
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            53, 'mmo_lev_turret', 'fp_lev_turret',
            (base[0] + 3.2, base[1] - 2.0, base[2]),
            'Bridge Turret Matrix',
        )
        for idx in range(2):
            off_y = -1.8 if idx == 0 else 1.8
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(
                ('g_wardroid02', 'g_wardroid01', 'g_assaultdroid01'),
                pos,
                tier='mob',
            )
            if res:
                self.stage2_droids.append(int(res[0]))
        ov_pos = self.daemon._safe_point((base[0] + 7.6, base[1] + 0.0, base[2]), clearance=0.85)
        ov_res = self.daemon._spawn_hostile_creature(
            ('n_admrlsaulkar', 'lev40_saulkarath', 'lev40_saulbridge', 'g_sithcomm02'),
            ov_pos,
            tier='champion',
        )
        if ov_res:
            sid, stpl, _ = ov_res
            self.stage2_overseer_id = int(sid)
            self.daemon._tune_npc_combat_ai(sid, stpl, tier='champion', hp_override=2200)
        fp_say(self.daemon, '[LEVIATHAN RAID 2/3] Admiral Saul Karath holds the Bridge — flip the War Droid IFF & bring down Karath!')

    def _override_stage2_droids(self, actor_name: str):
        if self.stage != 2:
            return
        self.droids_flipped = True
        flipped = 0
        for did in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('set_faction', int(did), 2)
                self.daemon._sandbox_op('vfx', 1011, int(did))
                flipped += 1
            except Exception:
                pass
        if self.stage2_overseer_id:
            self.daemon._send_npc_bark(
                self.stage2_overseer_id,
                'n_admrlsaulkar',
                tier='champion',
                custom_text='The War Droids turned! Seal the bridge bulkheads!',
                sound_entry=11,
                style=0,
                duration=4.0,
            )
            self.daemon._apply_npc_damage(self.stage2_overseer_id, 500)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        fp_say(self.daemon, f'[LEVIATHAN] {actor_name} flipped Bridge Turret IFF ({flipped} War Droids allied, -500 HP shield drop on Saul)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        pcount = max(2, len(self.daemon._active_guest_names))
        boss_pos = self.daemon._safe_point((base[0] + 6.8, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('lev40_darthmalak', 'g_darkjedi005'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
        )
        if res:
            cid, tpl, mhp = res
            self.boss_id = int(cid)
            target_hp = max(4200, 4200 + 800 * max(0, pcount - 2), int(mhp))
            tuned = self.daemon._tune_npc_combat_ai(
                self.boss_id, tpl, tier='raid_boss', hp_override=target_hp, player_count=pcount,
            )
            maxhp = int(tuned) if (tuned and int(tuned) > 0) else min(int(target_hp), 30000)
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            self.daemon.boss = dict(
                name='Darth Malak',
                tpl=tpl,
                add_tpl='lev40_sithtroopa',
                xp=1800,
                credits=1200,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='You stand aboard the Leviathan. Witness the true power of the Dark Side!',
                sound_entry=25,
                style=2,
                duration=4.5,
            )
            fp_say(self.daemon, 
                f'[LEVIATHAN RAID BOSS] Darth Malak ({maxhp} HP) engages with a Force Ward (80% DR) — shatter it with a 2P Combo or Ion/Thermal Grenade!'
            )

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=1800,
            credits=1200,
            announcement='[LEVIATHAN RAID CLEARED!] Darth Malak repelled — board the Extraction Shuttle!',
            is_raid=True,
            encounter_key='raid_leviathan',
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in ('fp_lev_slice', 'fp_lev_charge') and self.stage == 1:
            spec = {
                'button': 'Detention Lock',
                'title': 'DETENTION HANGAR LOCKDOWN',
                'text': 'Sith Marines guard the Leviathan docking clamp beside unstable hangar ordnance.\n\nTrigger overload?',
                'rows': [
                    '1. Overload Conduit & Detonate Charge (350 XP)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._detonate_stage1_mines(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_lev_turret' and self.stage == 2:
            spec = {
                'button': 'Bridge Turret',
                'title': 'LEVIATHAN BRIDGE MATRIX',
                'text': "Leviathan War Droids patrol Admiral Saul Karath's command deck.\n\nRewrite IFF keys to Allied?",
                'rows': [
                    '1. Flip War Droid IFF & Drop Saul Bridge Shield',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._override_stage2_droids(pname),
                    lambda: None,
                ],
            )
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        self.telegraphs.tick(now, clients)
        if self.stage == 1:
            alive = [
                gid for gid in self.stage1_guards
                if gid in by_id and not (by_id[gid] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_prop_id)
                self._remove_prop(self.mine_console_id)
                self.mine_prop_id = None
                self.mine_console_id = None
                self._reward_all_shard_players(350, 200)
                self._start_stage2()
        elif self.stage == 2:
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(600, 400)
                self._start_stage3()
        else:
            super().tick(by_id, clients, now)


class StarForgeRaidEncounterManager(FlashpointEncounterManager):
    """Endgame Raid (`raid_star_forge` -> `sta_m45ad`): Lv 20 in pure K1, Lv 50 in Combined + Hard Mode Crucible Darth Revan."""

    STAGE_TITLES = {
        1: 'Star Forge 1/3: Foundry Breach',
        2: 'Star Forge 2/3: Dark Masters',
        3: 'Star Forge 3/3: Darth Malak',
        4: 'Star Forge Destroyed!',
    }
    STAGE_DETAILS = {
        1: 'Overload Foundry or defeat Assault Droids',
        2: 'Use Force Suppressor & slay Dark Masters',
        3: 'Dodge Red Telegraphs, Soak & Sever Tanks!',
        4: 'Endgame cleared - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.stasis_tanks: list[int] = []
        self.next_drain_at: float = 0.0
        self.cadence = LegendaryCadence(STAR_FORGE_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=5.0)
        self.mech_seq: int = 0
        self.phase3_shatterpoint: bool = False
        self.dark_drains: int = 0
        self.secret_revan_unlocked: bool = False
        self.revan_phase: str = 'none'  # 'none' | 'altar_ready' | 'ritual' | 'boss'
        self.revan_altar_id: int | None = None
        self.stasis_check = malak_stasis_check()
        self.flame_check = malak_flame_check()
        self.last_check = None
        self._last_clients = []

    def current_objective(self) -> tuple[str, str]:
        lv50 = self._is_lv50_mode()
        title = self.STAGE_TITLES.get(self.stage, 'Star Forge Raid')
        detail = self.STAGE_DETAILS.get(self.stage, '')
        if self.stage == 3:
            if self.revan_phase == 'altar_ready':
                return 'Star Forge: Crucible Altar', 'Activate Crucible Altar for Darth Revan (or use Shuttle)'
            if self.revan_phase == 'ritual':
                return 'Star Forge: Awakening Ritual', 'Hold the Cyan Crucible Soak to summon Darth Revan!'
            if self.revan_phase == 'boss':
                return ('Secret Boss: Darth Revan (Lv50)' if lv50 else 'Secret Boss: Darth Revan (Lv20)'), 'Defeat the Dark Lord of the Crucible!'
            title = 'Star Forge 3/3: Darth Malak (Lv50)' if lv50 else 'Star Forge 3/3: Darth Malak (Lv20)'
        return title, detail

    def _start_stage1(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        droid_hp = 6200 if lv50 else 2600
        self.stage = 1
        self.revan_phase = 'none'
        self.secret_revan_unlocked = False
        self.dark_drains = 0
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_sf_foundry', 'fp_sf_foundry',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Foundry Overload Conduit',
        )
        for idx in range(3):
            off_y = (-2.0, 0.0, 2.0)[idx]
            pos = self.daemon._safe_point((base[0] + 6.0, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('g_assaultdroid03', 'g_assaultdroid02', 'g_assaultdroid01'),
                pos,
                tier='champion',
                target_level=t_lvl,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=droid_hp, target_level=t_lvl)
                self.stage1_guards.append(int(did))
        lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
        fp_say(self.daemon, f'[STAR FORGE RAID 1/3] {lvl_lbl} Assault Droids guard the Foundry — trigger the Overload Conduit or destroy all 3!')

    def _overload_foundry(self, actor_name: str):
        if self.stage != 1:
            return
        dmg = 2800 if self._is_lv50_mode() else 1400
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, dmg)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        fp_say(self.daemon, f'[STAR FORGE] {actor_name} overloaded the Foundry Conduit ({dmg} plasma arc across all Assault Droids)!')

    def _start_stage2(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        master_hp = 9800 if lv50 else 4200
        self.stage = 2
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            122, 'mmo_sf_suppressor', 'fp_sf_suppressor',
            (base[0] + 3.0, base[1] - 2.0, base[2]),
            'Rakatan Force Suppressor',
        )
        for idx in range(2):
            off_y = -1.8 if idx == 0 else 1.8
            pos = self.daemon._safe_point((base[0] + 6.5, base[1] + off_y, base[2]), clearance=0.85)
            res = self.daemon._spawn_hostile_creature(
                ('n_sithappren', 'g_darkjedi02', 'g_darkjedi005'),
                pos,
                tier='champion',
                target_level=t_lvl,
            )
            if res:
                mid, mtpl, _ = res
                self.daemon._tune_npc_combat_ai(mid, mtpl, tier='champion', hp_override=master_hp, target_level=t_lvl)
                self.stage2_droids.append(int(mid))
        lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
        fp_say(self.daemon, f'[STAR FORGE RAID 2/3] {lvl_lbl} Dark Jedi Masters bar the Viewing Deck — activate the Force Suppressor & defeat them!')

    def _trigger_suppressor(self, actor_name: str):
        if self.stage != 2:
            return
        dmg = 3200 if self._is_lv50_mode() else 1500
        for mid in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('vfx', 1011, int(mid))
            except Exception:
                pass
            self.daemon._apply_npc_damage(mid, dmg)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        fp_say(self.daemon, f'[STAR FORGE] {actor_name} fired the Rakatan Force Suppressor (-{dmg} HP & Ward disruption on Dark Masters)!')

    def _start_stage3(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else None
        self.stage = 3
        self.revan_phase = 'none'
        self.dark_drains = 0
        self.stasis_tanks = []
        self.next_drain_at = 0.0
        self.cadence.reset(initial_delay=5.0)
        self.mech_seq = 0
        self.phase3_shatterpoint = False
        raw_p = max(1, len(self.daemon._active_guest_names))
        pcount = max(4, raw_p) if lv50 else raw_p
        target_hp = (24000 + 6000 * min(4, max(0, pcount - 2))) if lv50 else (12000 + 4000 * min(4, max(0, pcount - 1)))
        boss_pos = self.daemon._safe_point((base[0] + 7.2, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('sta_45darthmalak', 'lev40_darthmalak', 'g_darkjedi005'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
            target_level=t_lvl,
        )
        for idx in range(2):
            off_y = -3.4 if idx == 0 else 3.4
            tid = self._spawn_term(
                151, 'mmo_sf_stasis', 'fp_sf_stasis',
                (base[0] + 5.6, base[1] + off_y, base[2]),
                f'Captive Jedi Stasis Tank {idx + 1}',
            )
            if tid:
                self.stasis_tanks.append(int(tid))
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            maxhp = self._tune_layered_boss(self.boss_id, tpl, target_hp, pcount, target_level=t_lvl)
            try:
                self.daemon._sandbox_op('vfx', 1011, self.boss_id)
            except Exception:
                pass
            lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
            self.daemon.boss = dict(
                name=f'Darth Malak ({lvl_lbl})',
                tpl=tpl,
                add_tpl='g_assaultdroid03',
                xp=6500 if lv50 else 3500,
                credits=5000 if lv50 else 2500,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id,
                tpl,
                tier='raid_boss',
                custom_text='The Star Forge feeds my power — destroy me if you can!',
                sound_entry=25,
                style=2,
                duration=4.5,
            )
            fp_say(self.daemon, 
                f'[STAR FORGE ENDGAME] Darth Malak ({self._boss_total_hp(self.boss_id, maxhp)} HP, {lvl_lbl}) rises! Leave a Stasis Tank unbroken or Drain Dark Force to unlock the Hard Mode Crucible!'
            )
            for gear_check in (self.stasis_check, self.flame_check):
                gear_check.reset()
                gear_check.announce(self.daemon)

    def _sever_stasis_tank(self, actor_name: str, client_entry, target_id: int, *, dark_drain: bool = False):
        if self.stage != 3 or self.revan_phase != 'none' or not self.stasis_tanks:
            return False
        tid = int(target_id) if int(target_id) in self.stasis_tanks else self.stasis_tanks[0]
        if tid in self.stasis_tanks:
            self.stasis_tanks.remove(tid)
        self._remove_prop(tid)
        if dark_drain:
            self.dark_drains += 1
        if client_entry is not None:
            self.daemon._grant_xp_and_credits(client_entry, 500, 0)
            if dark_drain:
                prec = self.daemon._ensure_player(actor_name, mark_dirty=True)
                prec['alignment'] = max(0, int(prec.get('alignment', 50)) - 10)
            else:
                prec = self.daemon._ensure_player(actor_name, mark_dirty=True)
                prec['alignment'] = min(100, int(prec.get('alignment', 50)) + 5)
        if self.boss_id:
            try:
                self.daemon._sandbox_op('vfx', 4004, int(self.boss_id))
            except Exception:
                pass
            if self.daemon.boss and self.daemon.boss.get('ward_active'):
                self.daemon.boss['ward_active'] = False
                self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 10.0
                self.daemon.wards_shattered += 1
            self.daemon._apply_npc_damage(self.boss_id, 2500)
            self.daemon._send_npc_bark(
                self.boss_id,
                (self.daemon.boss or {}).get('tpl') or 'sta_45darthmalak',
                tier='raid_boss',
                custom_text='My captive Force reservoirs — severed!',
                sound_entry=25,
                style=2,
                duration=4.0,
            )
        verb = 'drained Dark power from' if dark_drain else 'freed a Captive Jedi from'
        fp_say(self.daemon, 
            f'[STASIS CONDUIT SEVERED!] {actor_name} {verb} Stasis Tank #{tid}: -2500 backlash dmg to Malak & Force Ward SHATTERED ({len(self.stasis_tanks)} tanks left)!'
        )
        return True

    def _unlock_crucible_altar(self, clients):
        base = self._base()
        lv50 = self._is_lv50_mode()
        xp = 6500 if lv50 else 3500
        cred = 5000 if lv50 else 2500
        for tid in list(self.stasis_tanks):
            self._remove_prop(tid)
        self.stasis_tanks.clear()
        self.telegraphs.clear_all()
        self.boss_id = None
        self.daemon.boss = None
        self.daemon.boss_kills += 1
        self.secret_revan_unlocked = True
        self.revan_phase = 'altar_ready'
        for c in (clients or ()):
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            self.daemon._grant_xp_and_credits(c, xp, cred)
            raids_mod.award_raid_rewards(self.daemon, c, gname, 'raid_star_forge')
            if hasattr(self.daemon, 'grant_revan_echo'):
                self.daemon.grant_revan_echo(gname, 'star_forge')
        try:
            self.daemon.sync_vault_snapshots()
        except Exception:
            self.daemon._save_players()
        if self.extraction_shuttle_id is None:
            self.extraction_shuttle_id = self._spawn_term(
                103, 'mmo_shuttle_term', 'shuttle_term',
                (base[0] + 2.2, base[1] + 0.0, base[2]),
                'Extraction Shuttle Terminal',
            )
        self.revan_altar_id = self._spawn_term(
            133, 'mmo_sf_revan_altar', 'fp_sf_revan_altar',
            (base[0] + 6.2, base[1] + 0.0, base[2]),
            'Rakatan Crucible Altar',
        )
        fp_say(self.daemon, 
            '[HARD MODE UNLOCKED — THE UNBROKEN CRUCIBLE!] Darth Malak fell with unbroken Force reservoirs! Interact with the Rakatan Crucible Altar to summon DARTH REVAN (or depart via Shuttle)!'
        )

    def _begin_revan_awakening_ritual(self, actor_name: str):
        if self.stage != 3 or self.revan_phase != 'altar_ready':
            return False
        base = self._base()
        lv50 = self._is_lv50_mode()
        self.revan_phase = 'ritual'
        altar_pos = self.term_positions.get('fp_sf_revan_altar') or (base[0] + 6.2, base[1], base[2])
        self.telegraphs.spawn(
            self.telegraphs.next_id('sf_revan_soak'),
            'soak',
            altar_pos,
            3.2,
            dur_ms=5500,
            color_kind='soak',
            effect_kind='heal',
            amount=350 if lv50 else 150,
            min_soak=2 if lv50 else 1,
            strict_multiplayer=lv50,
            on_soak_pass=lambda *_a: self._summon_crucible_revan(),
            on_soak_fail=lambda inside_cnt, req_cnt: self._fail_revan_ritual(inside_cnt, req_cnt),
            label='Crucible Awakening Soak',
        )
        self.telegraphs.spawn(
            self.telegraphs.next_id('sf_plasma_l'),
            'circle',
            (altar_pos[0], altar_pos[1] - 4.2, altar_pos[2]),
            2.2,
            dur_ms=5000,
            color_kind='hazard',
            effect_kind='damage',
            amount=450 if lv50 else 180,
            label='Forge Plasma Flare',
        )
        self.telegraphs.spawn(
            self.telegraphs.next_id('sf_plasma_r'),
            'circle',
            (altar_pos[0], altar_pos[1] + 4.2, altar_pos[2]),
            2.2,
            dur_ms=5000,
            color_kind='hazard',
            effect_kind='damage',
            amount=450 if lv50 else 180,
            label='Forge Plasma Flare',
        )
        req_lbl = '2+ heroes' if lv50 else 'a hero'
        fp_say(self.daemon, f'[CRUCIBLE RITUAL] {actor_name} ignited the Rakatan Crucible Altar! Stand inside the Cyan Awakening Soak ({req_lbl}) for 5.5s!')
        return True

    def _fail_revan_ritual(self, inside_cnt: int, req_cnt: int):
        if self.revan_phase == 'ritual':
            self.revan_phase = 'altar_ready'
        fp_say(self.daemon, 
            f'[CRUCIBLE RITUAL FAILED ({inside_cnt}/{req_cnt})!] Not enough heroes held the Awakening Soak — Darth Revan rejected the summon. Interact with the Altar to try again!'
        )

    def _summon_crucible_revan(self):
        base = self._base()
        lv50 = self._is_lv50_mode()
        t_lvl = 50 if lv50 else 20
        self.revan_phase = 'boss'
        self._remove_prop(self.revan_altar_id)
        self.revan_altar_id = None
        self.cadence.reset(initial_delay=4.0)
        self.mech_seq = 0
        raw_p = max(1, len(self.daemon._active_guest_names))
        pcount = max(4, raw_p) if lv50 else raw_p
        target_hp = 36000 if lv50 else 15000
        rpos = self.daemon._safe_point((base[0] + 6.8, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_darthrevan', 'n_darthrevan002', 'revan_fake', 'g_darkjedi005'),
            rpos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
            target_level=t_lvl,
        )
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            maxhp = self._tune_layered_boss(self.boss_id, tpl, target_hp, pcount, target_level=t_lvl)
            try:
                self.daemon._sandbox_op('vfx', 4004, self.boss_id)
            except Exception:
                pass
            lvl_lbl = 'Lv 50' if lv50 else 'Lv 20'
            self.daemon.boss = dict(
                name=f'Darth Revan ({lvl_lbl})',
                tpl=tpl,
                add_tpl='g_assaultdroid03',
                xp=5000 if lv50 else 2500,
                credits=4000 if lv50 else 2000,
                anchor=rpos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id, tpl, tier='raid_boss',
                custom_text='The Star Forge was mine long before Malak claimed it — kneel!',
                sound_entry=11, style=2, duration=4.5,
            )
            if hasattr(self.daemon, 'broadcast_world_event'):
                self.daemon.broadcast_world_event(
                    'The Rakatan Crucible on the Star Forge has ignited — Secret Boss DARTH REVAN has been summoned!',
                    kind='flashpoint', phase='awake', key='revan:star_forge', name='Darth Revan',
                    what='the Rakatan Crucible on the Star Forge has ignited and Darth Revan walks there again')
            fp_say(self.daemon, 
                f'[SECRET BOSS SUMMONED!] DARTH REVAN — Dark Lord of the Sith ({self._boss_total_hp(self.boss_id, maxhp)} HP, {lvl_lbl}) takes command of the Star Forge!'
            )

    def _run_malak_telegraphs(self, bpos, ppts, now: float):
        if not ppts:
            return
        act = self.cadence.tick(now, len(ppts))
        if act is None:
            return
        lv50 = self._is_lv50_mode()
        dmg_nova = 420 if lv50 else 180
        dmg_cleave = 520 if lv50 else 210
        target_name, target_pos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        boss_lbl = 'Darth Revan' if self.revan_phase == 'boss' else 'Darth Malak'
        cost_note = f'(cost {act.cost}, {self.cadence.points}/{self.cadence.max_points} pts left)'
        if act.key == 'nova':
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_nova'),
                'circle',
                target_pos,
                act.radius,
                dur_ms=act.dur_ms,
                color_kind=act.color_kind,
                effect_kind=act.effect_kind,
                amount=dmg_nova,
                label=f"{boss_lbl}'s Force Storm" if self.revan_phase == 'boss' else "Malak's Dark Nova",
                now=now,
                cost=act.cost,
            )
            fp_say(self.daemon, f"[MECHANIC] {boss_lbl} targets {target_name} — step out of the red circle! {cost_note}")
        elif act.key == 'cleave':
            ang = self._aim_deg(bpos, target_pos)
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_cleave'),
                'cone',
                bpos,
                act.radius,
                facing_deg=ang,
                arc_deg=act.arc_deg,
                dur_ms=act.dur_ms,
                color_kind=act.color_kind,
                effect_kind=act.effect_kind,
                amount=dmg_cleave,
                label=act.name,
                now=now,
                cost=act.cost,
            )
            fp_say(self.daemon, f"[MECHANIC] {boss_lbl} winds up SITH SABER CLEAVE — clear the front cone! {cost_note}")
        else:
            soak_pos = self.daemon._safe_point((bpos[0] - 2.6, bpos[1] + 2.2, bpos[2]), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_surge'),
                'ring',
                bpos,
                act.radius,
                inner_radius=act.inner_radius,
                dur_ms=act.dur_ms,
                color_kind=act.color_kind,
                effect_kind=act.effect_kind,
                amount=dmg_nova,
                label=act.name,
                now=now,
                cost=act.cost,
            )
            self.telegraphs.spawn(
                self.telegraphs.next_id('sf_soak'),
                'soak',
                soak_pos,
                2.8,
                dur_ms=act.dur_ms,
                color_kind='soak',
                effect_kind='heal',
                amount=250 if lv50 else 120,
                min_soak=act.min_soak if lv50 else 1,
                strict_multiplayer=bool(act.strict_multiplayer and lv50),
                on_soak_pass=self._soak_shatter_callback(boss_lbl),
                on_soak_fail=self._soak_punish_callback(boss_lbl, bpos[0], bpos[1], bpos[2], dmg_cleave, 0),
                label='Jedi Resonance Conduit',
                now=now,
                cost=1,
            )
            need = '2+ heroes' if lv50 else 'an ally'
            fp_say(self.daemon, f"[MECHANIC] STAR FORGE SURGE! Stack inside the Cyan Soak ({need}) & dodge the outer red ring! {cost_note}")

    def _cleanup_all_encounter_entities(self):
        for tid in list(self.stasis_tanks):
            self._despawn_entity(tid)
        self.stasis_tanks = []
        self._despawn_entity(self.revan_altar_id)
        self.revan_altar_id = None
        self.next_drain_at = 0.0
        self.cadence.reset(initial_delay=5.0)
        self.mech_seq = 0
        self.phase3_shatterpoint = False
        self.dark_drains = 0
        self.secret_revan_unlocked = False
        self.stasis_check.reset()
        self.flame_check.reset()
        self.revan_phase = 'none'
        super()._cleanup_all_encounter_entities()

    def _finish_flashpoint(self, clients):
        for tid in list(self.stasis_tanks):
            self._remove_prop(tid)
        self.stasis_tanks.clear()
        self._remove_prop(self.revan_altar_id)
        self.revan_altar_id = None
        lv50 = self._is_lv50_mode()
        if self.revan_phase == 'boss':
            xp = 5000 if lv50 else 2500
            cred = 4000 if lv50 else 2000
            self._finish_operation(
                clients,
                xp=xp,
                credits=cred,
                announcement='[SECRET CRUCIBLE CLEARED!] DARTH REVAN defeated!',
                is_raid=True,
                revan_echo='star_forge',
                encounter_key='raid_star_forge_hm',
            )
            return
        xp = 6500 if lv50 else 3500
        cred = 5000 if lv50 else 2500
        lvl_lbl = 'Lv 50 Endgame' if lv50 else 'Lv 20'
        self._finish_operation(
            clients,
            xp=xp,
            credits=cred,
            announcement=f'[STAR FORGE DESTROYED!] Darth Malak ({lvl_lbl}) defeated!',
            is_raid=True,
            revan_echo='star_forge',
            encounter_key='raid_star_forge',
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_sf_foundry' and self.stage == 1:
            spec = {
                'button': 'Foundry Conduit',
                'title': 'STAR FORGE FOUNDRY',
                'text': 'Ancient Rakatan plasma surges beneath Assault Droids.\n\nOverload the Foundry Conduit?',
                'rows': [
                    '1. Overload Foundry Conduit (Plasma Arc)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._overload_foundry(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_sf_suppressor' and self.stage == 2:
            spec = {
                'button': 'Force Suppressor',
                'title': 'RAKATAN FORCE SUPPRESSOR',
                'text': 'Star Forge Dark Masters draw strength from the Viewing Deck spire.\n\nTrigger suppression field?',
                'rows': [
                    '1. Fire Force Suppressor (Wards + Dmg)',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._trigger_suppressor(pname),
                    lambda: None,
                ],
            )
            return True
        if role == 'fp_sf_stasis' and self.stage == 3 and self.revan_phase == 'none' and self.stasis_tanks:
            spec = {
                'button': 'Stasis Conduit',
                'title': 'CAPTIVE JEDI STASIS TANK',
                'text': 'Darth Malak feeds his Force Ward and vitality from captive Jedi inside this tank.\n\nAct before he drains it:',
                'rows': [
                    '1. Sever Stasis Conduit (-2500 Malak + Break Ward)',
                    '2. Drain Stasis Force (Dark Side, -2500 Malak)',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._sever_stasis_tank(pname, client_entry, target_id, dark_drain=False),
                    lambda: self._sever_stasis_tank(pname, client_entry, target_id, dark_drain=True),
                ],
            )
            return True
        if role == 'fp_sf_revan_altar' and self.stage == 3 and self.revan_phase == 'altar_ready':
            spec = {
                'button': 'Crucible Altar',
                'title': 'RAKATAN CRUCIBLE ALTAR',
                'text': 'Malak fell under Hard Mode.\n\nChannel the Awakening Soak with your party to summon Secret Boss DARTH REVAN?',
                'rows': [
                    '1. Begin Darth Revan Summoning Ritual',
                    '2. Cancel',
                ],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(
                cid,
                spec,
                [
                    lambda: self._begin_revan_awakening_ritual(pname),
                    lambda: None,
                ],
            )
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [
                did for did in self.stage1_guards
                if did in by_id and not (by_id[did] or {}).get('dead')
            ]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(1500 if self._is_lv50_mode() else 1000, 750)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            alive = [
                mid for mid in self.stage2_droids
                if mid in by_id and not (by_id[mid] or {}).get('dead')
            ]
            if self.stage2_droids and not alive:
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(2200 if self._is_lv50_mode() else 1500, 1000)
                self._start_stage3()
        elif self.stage == 3:
            if self.revan_phase in ('altar_ready', 'ritual'):
                self.telegraphs.tick(now, clients)
                return
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and (bobj is None or bobj.get('dead')):
                if self.revan_phase == 'none':
                    hard_mode = bool(self.stasis_tanks) or self.dark_drains >= 1
                    if hard_mode:
                        self._unlock_crucible_altar(clients)
                    else:
                        self._finish_flashpoint(clients)
                    return
                if self.revan_phase == 'boss':
                    self._finish_flashpoint(clients)
                    return
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                ehp, emhp = self._effective_hp(bid, hp, mhp)
                if self.revan_phase == 'none' and self._is_lv50_mode() and not self.phase3_shatterpoint and ehp <= int(emhp * 0.33):
                    self.phase3_shatterpoint = True
                    fp_say(self.daemon, "[PHASE 3 — SHATTERPOINT!] Malak fractures the tank's armor! Off-tank taunt & burn remaining HP!")
                self._run_malak_telegraphs(bpos, ppts, now)
                if self.revan_phase == 'none':
                    run_spaced_checks(self, (self.stasis_check, self.flame_check), bpos, clients, now)
                if self.revan_phase == 'none' and self.stasis_tanks and ehp <= int(emhp * 0.55) and now >= self.next_drain_at:
                    tid = self.stasis_tanks.pop(0)
                    self._remove_prop(tid)
                    healed_hp = min(mhp, hp + (5500 if self._is_lv50_mode() else 3500))
                    self.next_drain_at = now + 20.0
                    try:
                        self.daemon._sandbox_op('sethp', int(bid), int(healed_hp))
                    except Exception:
                        pass
                    bobj['hp'] = healed_hp
                    self.daemon.boss['ward_active'] = True
                    self.daemon.boss['ward_hp_floor'] = healed_hp
                    self.daemon.boss['ward_last_hp'] = healed_hp
                    self.daemon._send_npc_bark(
                        int(bid),
                        (self.daemon.boss or {}).get('tpl') or 'sta_45darthmalak',
                        tier='raid_boss',
                        custom_text='The Star Forge feeds my power — you cannot win!',
                        sound_entry=25,
                        style=2,
                        duration=4.5,
                    )
                    fp_say(self.daemon, 
                        f'[STAR FORGE DRAIN!] Darth Malak drained Stasis Tank #{tid} (HP -> {healed_hp}) and re-raised his Force Ward!'
                    )
            super().tick(by_id, clients, now)


class RavagerRaidEncounterManager(FlashpointEncounterManager):
    """KotOR II Lv 50 Endgame Raid (`raid_ravager` -> `852nih`): Bridge of the Ravager & Darth Nihilus."""

    STAGE_TITLES = {
        1: 'Ravager 1/3: Proton Breach',
        2: 'Ravager 2/3: Tractor Stabilizer',
        3: 'Ravager 3/3: Darth Nihilus (Lv50)',
        4: 'The Ravager Shattered!',
    }
    STAGE_DETAILS = {
        1: 'Arm Proton Core or slay Sith Boarding Party',
        2: 'Stabilize Deck & defeat Dark Masters',
        3: 'Stack 2P Void Breach Soaks & slay Nihilus!',
        4: 'Endgame cleared - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.cadence = LegendaryCadence(RAVAGER_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=4.5)
        self.mech_seq: int = 0
        self.phase2_hunger: bool = False
        self.void_check = nihilus_void_check()
        self.last_check = None
        self._last_clients = []

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_rav_core', 'fp_rav_core',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Mandalorian Proton Core',
        )
        for idx in range(4):
            off_y = (-2.6, -0.9, 0.9, 2.6)[idx]
            pos = self.daemon._safe_point((base[0] + 6.2, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('g_sithcomm002', 'g_sithtroop003', 'g_sithtroop004', 'g_sithtroop01'),
                pos,
                tier='champion',
                target_level=50,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=6400, target_level=50)
                self.stage1_guards.append(int(did))
        fp_say(self.daemon, '[RAVAGER RAID 1/3] Lv 50 Sith Commandos swarm the hangar — prime the Proton Core or wipe them out!')

    def _arm_proton_core(self, actor_name: str):
        if self.stage != 1:
            return
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, 3400)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        fp_say(self.daemon, f'[RAVAGER] {actor_name} armed the Mandalorian Proton Core (3400 thermal blast across Sith Raiders)!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.stage2_droids = []
        self.stage2_overseer_id = None
        self.turret_console_id = self._spawn_term(
            154, 'mmo_rav_beam', 'fp_rav_beam',
            (base[0] + 3.0, base[1] - 2.0, base[2]),
            'Bridge Mass-Shadow Stabilizer',
        )
        for idx in range(2):
            off_y = -2.0 if idx == 0 else 2.0
            pos = self.daemon._safe_point((base[0] + 6.6, base[1] + off_y, base[2]), clearance=0.85)
            res = self.daemon._spawn_hostile_creature(
                ('g_dark_jed01m001', 'g_dark_jed01f001', 'g_darkjedi005'),
                pos,
                tier='champion',
                target_level=50,
            )
            if res:
                mid, mtpl, _ = res
                self.daemon._tune_npc_combat_ai(mid, mtpl, tier='champion', hp_override=10500, target_level=50)
                self.stage2_droids.append(int(mid))
        fp_say(self.daemon, "[RAVAGER RAID 2/3] Lv 50 Sith Masters guard the Bridge — trigger the Mass-Shadow Stabilizer & slay them!")

    def _fire_stabilizer(self, actor_name: str):
        if self.stage != 2:
            return
        for mid in list(self.stage2_droids):
            try:
                self.daemon._sandbox_op('vfx', 1011, int(mid))
            except Exception:
                pass
            self.daemon._apply_npc_damage(mid, 3800)
        self._remove_prop(self.turret_console_id)
        self.turret_console_id = None
        fp_say(self.daemon, f'[RAVAGER] {actor_name} slammed the Mass-Shadow Stabilizer (-3800 HP to Nihilus Guard)!')

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.cadence.reset(initial_delay=4.5)
        self.mech_seq = 0
        self.phase2_hunger = False
        self.void_check.reset()
        pcount = max(4, len(self.daemon._active_guest_names))
        target_hp = 38000 + 6000 * min(4, max(0, pcount - 2))
        boss_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_darthnihilu001', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos,
            boss_buff=True,
            tier='raid_boss',
            player_count=pcount,
            target_level=50,
        )
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            maxhp = self._tune_layered_boss(self.boss_id, tpl, target_hp, pcount, target_level=50)
            self.daemon.boss = dict(
                name='Darth Nihilus (Lv 50)',
                tpl=tpl,
                add_tpl='g_dark_jed01m001',
                xp=7500,
                credits=6000,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id, tpl, tier='raid_boss',
                custom_text='The Wound in the Force answers — hunger consumes you all!',
                sound_entry=11, style=2, duration=4.5,
            )
            fp_say(self.daemon, 
                f'[RAVAGER ENDGAME] Darth Nihilus ({self._boss_total_hp(self.boss_id, maxhp)} HP, Lv 50) manifests! Dodge Drain Life circles & share 2P Void Breach soaks!'
            )
            self.void_check.announce(self.daemon)

    def _cleanup_all_encounter_entities(self):
        self.cadence.reset(initial_delay=4.5)
        self.mech_seq = 0
        self.phase2_hunger = False
        self.void_check.reset()
        super()._cleanup_all_encounter_entities()

    def _run_nihilus_telegraphs(self, bpos, ppts, now: float):
        if not ppts:
            return
        act = self.cadence.tick(now, len(ppts))
        if act is None:
            return
        tname, tpos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        cost_note = f'(cost {act.cost}, {self.cadence.points}/{self.cadence.max_points} pts left)'
        if act.key == 'drain':
            self.telegraphs.spawn(
                self.telegraphs.next_id('nih_drain'),
                'circle', tpos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=480, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] DRAIN LIFE NOVA on {tname} — run out of the red pool! {cost_note}')
        elif act.key == 'soak':
            soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.4, float(bpos[1]), float(bpos[2])), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('nih_soak'),
                'soak', soak_pos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=300, min_soak=act.min_soak, strict_multiplayer=act.strict_multiplayer,
                on_soak_pass=self._soak_shatter_callback('Darth Nihilus'),
                on_soak_fail=self._soak_punish_callback('Darth Nihilus', bpos[0], bpos[1], bpos[2], 560, 2200),
                label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] VOID BREACH! 2+ players MUST soak the Cyan Anchor or Nihilus heals +2200! {cost_note}')
        else:
            self.telegraphs.spawn(
                self.telegraphs.next_id('nih_ring'),
                'ring', bpos, act.radius, inner_radius=act.inner_radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=460, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] FORCE REPULSE RING — stand close inside the safe center (< 4m)! {cost_note}')

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=7500,
            credits=6000,
            announcement='[RAVAGER DESTROYED!] Darth Nihilus consumed!',
            is_raid=True,
            revan_echo='ravager',
            encounter_key='raid_ravager',
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_rav_core' and self.stage == 1:
            spec = {
                'button': 'Proton Core',
                'title': 'MANDALORIAN PROTON CORE',
                'text': 'Overcharge the Bridge Proton Core against Lv 50 Sith Raiders?',
                'rows': ['1. Detonate Proton Core (3400 AoE)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._arm_proton_core(pname), lambda: None])
            return True
        if role == 'fp_rav_beam' and self.stage == 2:
            spec = {
                'button': 'Mass-Shadow',
                'title': 'BRIDGE MASS-SHADOW',
                'text': 'Pulse bridge gravity plates to shatter Sith Guard wards?',
                'rows': ['1. Pulse Stabilizer (-3800 Dark Masters)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._fire_stabilizer(pname), lambda: None])
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [did for did in self.stage1_guards if did in by_id and not (by_id[did] or {}).get('dead')]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(1800, 1000)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            alive = [mid for mid in self.stage2_droids if mid in by_id and not (by_id[mid] or {}).get('dead')]
            if self.stage2_droids and not alive:
                self._remove_prop(self.turret_console_id)
                self.turret_console_id = None
                self._reward_all_shard_players(2400, 1400)
                self._start_stage3()
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                hp = int(bobj.get('hp') or 0)
                mhp = max(self.daemon.boss['maxhp'], int(bobj.get('maxhp') or 1))
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                ehp, emhp = self._effective_hp(bid, hp, mhp)
                if not self.phase2_hunger and ehp <= int(emhp * 0.50):
                    self.phase2_hunger = True
                    fp_say(self.daemon, '[PHASE 2 — FORCE HUNGER!] Nihilus devours ambient Force energy! Never soak alone!')
                self._run_nihilus_telegraphs(bpos, ppts, now)
                self.void_check.run(self, bpos, clients, now)
            super().tick(by_id, clients, now)


# GEARCHECK-1 (#270): Darth Traya's Mind Shatter, a lethal Mind check (tier III). It covers her whole platform.
TRAYA_MIND_RADIUS_M = 30.0
TRAYA_MIND_FIRST_SEC = 25.0
TRAYA_MIND_EVERY_SEC = (50.0, 65.0)
TRAYA_MIND_WARNING = 'Darth Traya draws the Force inward. Her scream will shatter any mind not behind a mind ward.'
TRAYA_THREAT = ' She breaks minds: only a mind ward holds against her.'


def fp_callout(daemon, seen: str, raw: str) -> None:
    """A check callout: plain words to players, the raw line to admins (#268)."""
    if hasattr(daemon, '_callout'):
        daemon._callout(seen, raw)
    else:
        daemon._say(seen)


class BossGearCheck:
    """One raid boss's timed lethal gear check (GEARCHECK-1): `first_sec` into the boss's fight, then every
    `every_sec`, warned TELEGRAPH_MS ahead over a circle around the boss. Off when the server's boss_gear_checks is
    off. The manager keeps `last_check` (the last result) and `_last_clients`."""

    def __init__(self, key: str, boss: str, label: str, *, warning: str, threat: str, killed_phrase: str,
                 radius: float, first_sec: float, every_sec: tuple, tag: str):
        self.key, self.boss, self.label, self.tag = key, boss, label, tag
        self.warning, self.threat, self.killed_phrase = warning, threat, killed_phrase
        self.radius, self.first_sec, self.every_sec = float(radius), float(first_sec), tuple(every_sec)
        self.next_at = None

    def reset(self) -> None:
        self.next_at = None

    def announce(self, daemon) -> None:
        """Name the threat in plain words when the boss appears (decision 3)."""
        if checks_mod.enabled(daemon):
            kind = checks_mod.check_kind(self.key)
            fp_callout(daemon, self.threat, f'[CHECK] {self.boss} checks {kind.key.title()} ({kind.ward_name}).')

    def run(self, mgr, pos, clients, now: float) -> bool:
        daemon = mgr.daemon
        if not checks_mod.enabled(daemon):
            return False
        mgr._last_clients = list(clients or ())
        if self.next_at is None:
            self.next_at = now + self.first_sec
            return False
        if now < self.next_at:
            return False
        self.next_at = now + random.uniform(*self.every_sec)

        def done(result):
            mgr.last_check = result
        checks_mod.start_check(
            mgr.telegraphs, key=self.key, boss=self.boss, label=self.label, pos=pos, radius=self.radius,
            warning=self.warning, now=now, sandbox_op=daemon._sandbox_op, clients_fn=lambda: mgr._last_clients,
            callout=lambda seen, raw: fp_callout(daemon, seen, raw), killed_phrase=self.killed_phrase,
            on_result=done, tag=self.tag,
        )
        return True


# GEARCHECK-1 (#270): Darth Nihilus's Force Hunger, a lethal Void check (tier III), over his whole bridge.
NIHILUS_VOID_RADIUS_M = 30.0
NIHILUS_VOID_FIRST_SEC = 30.0
NIHILUS_VOID_EVERY_SEC = (55.0, 70.0)
NIHILUS_VOID_WARNING = 'Darth Nihilus opens his hunger. It will tear the Force out of anyone not wrapped in a void-warded weave.'
NIHILUS_THREAT = 'He feeds on the Force: only a void-warded weave holds against him.'


# Darth Sion's Pain Wave, the same Void check, over the Trayus Core floor (stage 2).
SION_VOID_RADIUS_M = 25.0
SION_VOID_FIRST_SEC = 20.0
SION_VOID_EVERY_SEC = (45.0, 60.0)
SION_VOID_WARNING = 'Darth Sion gathers his pain into the Force. The wave will tear through anyone not wrapped in a void-warded weave.'
SION_THREAT = 'His pain rides the Force: only a void-warded weave holds against it.'


# Darth Malak's Stasis Field (Star Forge stage 3, tier II): a lethal Stasis check over his platform.
MALAK_STASIS_RADIUS_M = 25.0
MALAK_STASIS_FIRST_SEC = 25.0
MALAK_STASIS_EVERY_SEC = (50.0, 65.0)
MALAK_STASIS_WARNING = 'Darth Malak raises the Star Forge\'s stasis field. It will lock and crush anyone without a stasis dampener.'
MALAK_THREAT = 'He holds his enemies still for the kill: only a stasis dampener holds against him.'


# His Plasma Vent, a lethal Flame check (fire resistance 10, a Heat-Sink Weave): his second tier II check.
MALAK_FLAME_RADIUS_M = 25.0
MALAK_FLAME_FIRST_SEC = 45.0
MALAK_FLAME_EVERY_SEC = (50.0, 65.0)
MALAK_FLAME_WARNING = ('Darth Malak opens the Star Forge\'s plasma vents. The fire will burn through anyone not '
                       'wrapped in a heat-sink weave.')
MALAK_FLAME_THREAT = 'He calls the Forge\'s fire down on his enemies: only a heat-sink weave holds against it.'
# Two checks on one boss never land together: when one fires, the other waits at least this long.
CHECK_SPACING_SEC = 10.0


def malak_stasis_check() -> BossGearCheck:
    return BossGearCheck('stasis', 'Darth Malak', 'Stasis Field', warning=MALAK_STASIS_WARNING, threat=MALAK_THREAT,
                         killed_phrase='The stasis field crushes', radius=MALAK_STASIS_RADIUS_M,
                         first_sec=MALAK_STASIS_FIRST_SEC, every_sec=MALAK_STASIS_EVERY_SEC, tag='malak_stasis')


def malak_flame_check() -> BossGearCheck:
    return BossGearCheck('flame', 'Darth Malak', 'Plasma Vent', warning=MALAK_FLAME_WARNING, threat=MALAK_FLAME_THREAT,
                         killed_phrase='The plasma vent burns through', radius=MALAK_FLAME_RADIUS_M,
                         first_sec=MALAK_FLAME_FIRST_SEC, every_sec=MALAK_FLAME_EVERY_SEC, tag='malak_flame')


def run_spaced_checks(mgr, gear_checks, pos, clients, now: float) -> bool:
    """Run a boss's checks in turn. When one fires, every other waits at least CHECK_SPACING_SEC, so two lethal
    checks never share a warning. Returns True when a check started."""
    started = False
    for gear_check in gear_checks:
        if gear_check.run(mgr, pos, clients, now):
            started = True
            for other in gear_checks:
                if other is not gear_check and other.next_at is not None:
                    other.next_at = max(other.next_at, now + CHECK_SPACING_SEC)
    return started


def sion_void_check() -> BossGearCheck:
    return BossGearCheck('void', 'Darth Sion', 'Pain Wave', warning=SION_VOID_WARNING, threat=SION_THREAT,
                         killed_phrase='The wave of pain tears through', radius=SION_VOID_RADIUS_M,
                         first_sec=SION_VOID_FIRST_SEC, every_sec=SION_VOID_EVERY_SEC, tag='sion_void')


def traya_mind_check() -> BossGearCheck:
    return BossGearCheck('mind', 'Darth Traya', 'Mind Shatter', warning=TRAYA_MIND_WARNING,
                         threat=TRAYA_THREAT.strip(), killed_phrase='The scream shatters the minds of',
                         radius=TRAYA_MIND_RADIUS_M, first_sec=TRAYA_MIND_FIRST_SEC, every_sec=TRAYA_MIND_EVERY_SEC,
                         tag='traya_mind')


def nihilus_void_check() -> BossGearCheck:
    return BossGearCheck('void', 'Darth Nihilus', 'Force Hunger', warning=NIHILUS_VOID_WARNING,
                         threat=NIHILUS_THREAT, killed_phrase='The hunger tears the Force out of',
                         radius=NIHILUS_VOID_RADIUS_M, first_sec=NIHILUS_VOID_FIRST_SEC,
                         every_sec=NIHILUS_VOID_EVERY_SEC, tag='nihilus_void')


class TrayusCoreRaidEncounterManager(FlashpointEncounterManager):
    """Malachor V Trayus Core Lv 50 Endgame Raid (`raid_trayus` -> `907mal`): Sion & Darth Traya.

    With boss gear checks on (GEARCHECK-1), Traya's Mind Shatter comes 25 s into her fight and every 50-65 s after,
    warned 3 s ahead: it kills everyone on her platform without a crafted mind ward."""

    STAGE_TITLES = {
        1: 'Trayus 1/3: Sith Vanguard',
        2: 'Trayus 2/3: Darth Sion (Lv50)',
        3: 'Trayus 3/3: Darth Traya (Lv50)',
        4: 'Malachor V Purged!',
    }
    STAGE_DETAILS = {
        1: 'Clear Trayus Assassins & Marauders',
        2: 'Shatter Sion Will & dodge Pain Cones',
        3: 'Dodge Telekinetic Sabers & Soak Crush!',
        4: 'Endgame cleared - use Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.sion_cadence = LegendaryCadence(SION_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=4.5)
        self.cadence = LegendaryCadence(TRAYA_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=4.0)
        self.mind_check = traya_mind_check()
        self.void_check = sion_void_check()
        self.last_check = None
        self._last_clients = []
        self.mech_seq: int = 0
        self.saber_adds: list[int] = []

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.stage1_guards = []
        self.mine_console_id = self._spawn_term(
            23, 'mmo_tr_conduit', 'fp_tr_conduit',
            (base[0] + 2.8, base[1] + 1.8, base[2]),
            'Malachor Core Conduit',
        )
        for idx in range(3):
            off_y = (-2.2, 0.0, 2.2)[idx]
            pos = self.daemon._safe_point((base[0] + 6.2, base[1] + off_y, base[2]), clearance=0.80)
            res = self.daemon._spawn_hostile_creature(
                ('g_sithass002', 'g_sithass003', 'g_darkjedi005'),
                pos, tier='champion', target_level=50,
            )
            if res:
                did, dtpl, _ = res
                self.daemon._tune_npc_combat_ai(did, dtpl, tier='champion', hp_override=7200, target_level=50)
                self.stage1_guards.append(int(did))
        fp_say(self.daemon, '[TRAYUS CORE 1/3] Lv 50 Sith Assassins cloak the approach — surge the Core Conduit or eliminate them!')

    def _surge_conduit(self, actor_name: str):
        if self.stage != 1:
            return
        for did in list(self.stage1_guards):
            try:
                self.daemon._sandbox_op('vfx', 4004, int(did))
            except Exception:
                pass
            self.daemon._apply_npc_damage(did, 3500)
        self._remove_prop(self.mine_console_id)
        self.mine_console_id = None
        fp_say(self.daemon, f'[TRAYUS CORE] {actor_name} overloaded the Core Conduit (-3500 shock across Sith Assassins)!')

    def _start_stage2(self):
        base = self._base()
        self.stage = 2
        self.sion_cadence.reset(initial_delay=4.5)
        self.mech_seq = 0
        self.void_check.reset()
        pos = self.daemon._safe_point((base[0] + 7.0, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('n_darthsion', 'n_darthsion001', 'g_sithass003', 'g_darkjedi005'),
            pos, tier='raid_boss', player_count=max(4, len(self.daemon._active_guest_names)), target_level=50,
        )
        self.stage2_overseer_id = None
        sion_hp = 22000
        if res:
            cid, tpl, _ = res
            self.stage2_overseer_id = int(cid)
            stuned = self.daemon._tune_npc_combat_ai(self.stage2_overseer_id, tpl, tier='raid_boss', hp_override=22000, player_count=4, target_level=50)
            if stuned and int(stuned) > 0:
                sion_hp = int(stuned)
        fp_say(self.daemon, f'[TRAYUS CORE 2/3] DARTH SION, Lord of Pain (Lv 50, {sion_hp} HP) blocks the Core! Dodge Pain Slam cones!')
        self.void_check.announce(self.daemon)

    def _start_stage3(self):
        base = self._base()
        self.stage = 3
        self.saber_adds = []
        self.cadence.reset(initial_delay=4.0)
        self.mech_seq = 0
        self.mind_check.reset()
        pcount = max(4, len(self.daemon._active_guest_names))
        target_hp = 42000 + 6000 * min(4, max(0, pcount - 2))
        boss_pos = self.daemon._safe_point((base[0] + 7.4, base[1] + 0.0, base[2]), clearance=0.95)
        res = self.daemon._spawn_hostile_creature(
            ('p_kreia_evil001', 'n_darthtraya', 'g_darkjedi005', 'g_darkjedi01'),
            boss_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        for idx in range(3):
            ang = idx * (2.0 * math.pi / 3.0)
            spos = self.daemon._safe_point((boss_pos[0] + math.cos(ang) * 2.4, boss_pos[1] + math.sin(ang) * 2.4, boss_pos[2]), clearance=0.65)
            sres = self.daemon._spawn_hostile_creature(('c_lightsaber004', 'g_sithass002'), spos, tier='champion', target_level=50)
            if sres:
                sid, stpl, _ = sres
                self.daemon._tune_npc_combat_ai(sid, stpl, tier='champion', hp_override=5500, target_level=50)
                self.saber_adds.append(int(sid))
        if res:
            cid, tpl, _ = res
            self.boss_id = int(cid)
            maxhp = self._tune_layered_boss(self.boss_id, tpl, target_hp, pcount, target_level=50)
            self.daemon.boss = dict(
                name='Darth Traya (Lv 50)',
                tpl=tpl,
                add_tpl='c_lightsaber004',
                xp=9000,
                credits=7500,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            fp_say(self.daemon, 
                f'[TRAYUS CORE ENDGAME] Darth Traya ({self._boss_total_hp(self.boss_id, maxhp)} HP, Lv 50) & 3 Floating Sabers awaken! Dodge Telekinetic Barrages & share Malachor Echo soaks!'
            )
            self.mind_check.announce(self.daemon)

    def _cleanup_all_encounter_entities(self):
        for sid in list(self.saber_adds):
            self._despawn_entity(sid)
        self.saber_adds = []
        self.sion_cadence.reset(initial_delay=4.5)
        self.cadence.reset(initial_delay=4.0)
        self.mech_seq = 0
        self.mind_check.reset()
        self.void_check.reset()
        super()._cleanup_all_encounter_entities()

    def _run_sion_telegraphs(self, spos, ppts, now: float):
        if not ppts:
            return
        act = self.sion_cadence.tick(now, len(ppts))
        if act is None:
            return
        _tn, tpos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        ang = self._aim_deg(spos, tpos)
        self.telegraphs.spawn(
            self.telegraphs.next_id('sion_slam'),
            'cone', spos, act.radius, facing_deg=ang, arc_deg=act.arc_deg, dur_ms=act.dur_ms,
            color_kind=act.color_kind, effect_kind=act.effect_kind, amount=490, label=act.name, now=now, cost=act.cost,
        )
        cost_note = f'(cost {act.cost}, {self.sion_cadence.points}/{self.sion_cadence.max_points} pts left)'
        fp_say(self.daemon, f'[MECHANIC] Darth Sion slams PAIN CLEAVE — get behind him! {cost_note}')

    def _run_traya_telegraphs(self, bpos, ppts, now: float):
        if not ppts:
            return
        act = self.cadence.tick(now, len(ppts))
        if act is None:
            return
        tname, tpos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        cost_note = f'(cost {act.cost}, {self.cadence.points}/{self.cadence.max_points} pts left)'
        if act.key == 'traya_sabers':
            self.telegraphs.spawn(
                self.telegraphs.next_id('traya_sabers'),
                'circle', tpos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=520, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] TELEKINETIC SABER STORM beneath {tname} — move! {cost_note}')
        else:
            soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.2, float(bpos[1]), float(bpos[2])), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('traya_soak'),
                'soak', soak_pos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=350, min_soak=act.min_soak, strict_multiplayer=act.strict_multiplayer,
                on_soak_pass=self._soak_shatter_callback('Darth Traya'),
                on_soak_fail=self._soak_punish_callback('Darth Traya', bpos[0], bpos[1], bpos[2], 580, 0),
                label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] MALACHOR ECHO! 2+ players MUST soak the Cyan Seal to break Force Crush! {cost_note}')

    def _finish_flashpoint(self, clients):
        self._finish_operation(
            clients,
            xp=9000,
            credits=7500,
            announcement='[TRAYUS CORE CLEARED!] Darth Sion & Darth Traya vanquished!',
            is_raid=True,
            revan_echo='malachor',
            encounter_key='raid_trayus',
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role == 'fp_tr_conduit' and self.stage == 1:
            spec = {
                'button': 'Core Conduit',
                'title': 'MALACHOR CORE CONDUIT',
                'text': 'Discharge Malachor storm energy into Lv 50 Trayus Assassins?',
                'rows': ['1. Surge Core Conduit (-3500 AoE)', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._surge_conduit(pname), lambda: None])
            return True
        return False

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            alive = [did for did in self.stage1_guards if did in by_id and not (by_id[did] or {}).get('dead')]
            if self.stage1_guards and not alive:
                self._remove_prop(self.mine_console_id)
                self.mine_console_id = None
                self._reward_all_shard_players(2000, 1200)
                self._start_stage2()
        elif self.stage == 2:
            self.telegraphs.tick(now, clients)
            ov = by_id.get(self.stage2_overseer_id) if self.stage2_overseer_id else None
            if self.stage2_overseer_id and (ov is None or ov.get('dead')):
                self._reward_all_shard_players(3500, 2000)
                self._start_stage3()
            elif ov is not None:
                ppts = self._player_positions(clients, by_id)
                if ppts:
                    self._run_sion_telegraphs(ov.get('position') or self._base(), ppts, now)
                self.void_check.run(self, ov.get('position') or self._base(), clients, now)
        elif self.stage == 3:
            bid = self.boss_id or (self.daemon.boss or {}).get('id')
            bobj = by_id.get(bid) if bid else None
            if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                ppts = self._player_positions(clients, by_id)
                self._run_traya_telegraphs(bpos, ppts, now)
                self.mind_check.run(self, bpos, clients, now)
            super().tick(by_id, clients, now)


class RevanApexRaidEncounterManager(FlashpointEncounterManager):
    """Apex Lv 50 Event-Summon Raid (`raid_revan` -> `711kor`):
    4 Galaxy Echo Beacons + Simultaneous Twin Polarity Ritual -> Darth Revan & Revan the Prodigal Knight -> Revan Reborn!
    """

    BEACONS = (
        ('star_forge', 'fp_rev_beacon_sf', 'Star Forge Echo [Malak]', (-2.0, 2.2), ('npc_v_malak', 'g_dark_jed01m', 'g_darkjedi005')),
        ('ravager', 'fp_rev_beacon_rav', 'Hunger Echo [Nihilus]', (2.0, 2.2), ('g_dark_jed01m', 'g_darkjedi005')),
        ('malachor', 'fp_rev_beacon_tr', 'Betrayal Echo [Traya]', (-2.0, 5.2), ('g_sithass01', 'g_darkjedi005')),
        ('rift', 'fp_rev_beacon_rift', 'Relic Rift Echo [Tomb]', (2.0, 5.2), ('hssiss', 'shyrack_wyrm', 'g_darkjedi01')),
    )
    BEACON_BY_ROLE = {b[1]: b for b in BEACONS}

    STAGE_TITLES = {
        1: 'Secret Tomb: Dormant Mirror (0/4)',
        2: 'Secret Tomb: Twin Polarity Ritual',
        3: 'Twin Revans: Split Soul (Lv50)',
        4: 'Revan Crucible Conquered!',
    }
    STAGE_DETAILS = {
        1: 'Light 4 Echo Beacons to wake Mirror',
        2: '1 Light Hero Left + 1 Dark Hero Right!',
        3: 'Keep Twin Revans within 20% HP!',
        4: 'Apex Dual-Revan cleared - Shuttle',
    }

    def __init__(self, daemon):
        super().__init__(daemon)
        self.beacon_props: dict[str, int] = {}
        self.beacon_guards: dict[str, list[int]] = {}
        self.lit_beacons: set[str] = set()
        self.mirror_id: int | None = None
        self.mirror_pos: tuple[float, float, float] | None = None
        self.light_pad: tuple[float, float, float] | None = None
        self.dark_pad: tuple[float, float, float] | None = None
        self.ritual_resolve_at: float = 0.0
        self.dark_revan_id: int | None = None
        self.light_revan_id: int | None = None
        self.reborn_id: int | None = None
        self.twin_active: bool = False
        self._twins_seen_live: bool = False
        self.reborn_active: bool = False
        self.twin_cadence = LegendaryCadence(TWIN_REVAN_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=4.5)
        self.cadence = LegendaryCadence(REVAN_REBORN_LEGENDARY_ACTIONS, telegraphs=self.telegraphs, initial_delay=3.5)
        self.next_balance_at: float = 0.0
        self.mech_seq: int = 0
        self.pylon_ids: list[int] = []

    def current_objective(self) -> tuple[str, str]:
        if self.stage == 1:
            return (
                f'Secret Tomb: Mirror ({len(self.lit_beacons)}/4)',
                'Ignite 4 Beacons, then use Mirror!',
            )
        if self.stage == 2:
            return ('Twin Polarity Ritual', 'Hold Left Cyan & Right Red Pads!')
        if self.stage == 3:
            if self.reborn_active:
                return ('Revan Reborn (Lv50)', 'Shatter Pylons & slay Revan Reborn!')
            return ('Twin Revans (Lv50)', 'Keep Twin Revans within 20% HP!')
        return (self.STAGE_TITLES.get(self.stage, 'Secret Tomb'), self.STAGE_DETAILS.get(self.stage, ''))

    def _start_stage1(self):
        base = self._base()
        self.stage = 1
        self.beacon_props.clear()
        self.beacon_guards.clear()
        self.lit_beacons.clear()
        self.dark_revan_id = None
        self.light_revan_id = None
        self.reborn_id = None
        self.boss_id = None
        self.daemon.boss = None
        self.twin_active = False
        self.reborn_active = False
        self.ritual_resolve_at = 0.0

        for ekey, role, name, (ox, oy), _tpls in self.BEACONS:
            pid = self._spawn_term(133, f'mmo_{role}', role, (base[0] + ox, base[1] + oy, base[2]), name)
            if pid:
                self.beacon_props[ekey] = int(pid)
        mpos = self.daemon._safe_point((base[0] + 0.0, base[1] + 3.7, base[2]), clearance=0.85)
        self.mirror_pos = mpos
        self.mirror_id = self._spawn_term(92, 'mmo_fp_rev_mirror', 'fp_rev_mirror', mpos, 'Shattered Mirror of Revan')
        fp_say(self.daemon, 
            "[SECRET TOMB] The cavern stands silent — NO Revan awaits an idle wanderer. Ignite all 4 Galaxy Echo Beacons & wake the Shattered Mirror!"
        )

    def _compute_polarity_pads(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
        center = self.mirror_pos or self._base()
        cand_x = (
            self.daemon._safe_point((center[0] - 2.5, center[1], center[2]), clearance=0.6),
            self.daemon._safe_point((center[0] + 2.5, center[1], center[2]), clearance=0.6),
        )
        cand_y = (
            self.daemon._safe_point((center[0], center[1] - 3.0, center[2]), clearance=0.6),
            self.daemon._safe_point((center[0], center[1] + 3.0, center[2]), clearance=0.6),
        )
        dx = math.hypot(cand_x[0][0] - cand_x[1][0], cand_x[0][1] - cand_x[1][1])
        dy = math.hypot(cand_y[0][0] - cand_y[1][0], cand_y[0][1] - cand_y[1][1])
        return cand_x if (dx >= 4.4 or dx >= dy) else cand_y

    def _shard_holds_echo(self, echo_key: str, actor_name: str, clients=None) -> str | None:
        names = [actor_name]
        for c in (clients or ()):
            g = c.get('guest') or {}
            nm = str(g.get('name') or c.get('name') or '')
            if nm and nm not in names:
                names.append(nm)
        for nm in names:
            try:
                prec = self.daemon._ensure_player(nm, refresh_from_disk=True)
            except TypeError:
                prec = self.daemon._ensure_player(nm)
            if echo_key in (prec.get('revan_echoes') or ()):
                return nm
        return None

    def _ignite_beacon(self, echo_key: str, actor_name: str, via: str = 'Echo'):
        if echo_key in self.lit_beacons:
            return
        self.lit_beacons.add(echo_key)
        self.beacon_guards.pop(echo_key, None)
        pid = self.beacon_props.pop(echo_key, None)
        if pid:
            try:
                self.daemon._sandbox_op('vfx', 4004, int(pid))
            except Exception:
                pass
            self._remove_prop(pid)
        left = 4 - len(self.lit_beacons)
        if left == 0:
            fp_say(self.daemon, 
                f'[ALL 4 ECHOES LIT!] {actor_name} ignited {echo_key} ({via})! Step to the Shattered Mirror Shrine to begin the Twin Polarity Ritual!'
            )
        else:
            fp_say(self.daemon, 
                f'[BEACON LIT ({len(self.lit_beacons)}/4)] {actor_name} awakened {echo_key} ({via}) — {left} Echo Beacon(s) remain!'
            )

    def _summon_beacon_trial(self, echo_key: str, role: str, actor_name: str, templates: tuple):
        if echo_key in self.lit_beacons or self.beacon_guards.get(echo_key):
            return
        pos0 = self.term_positions.get(role) or self._base()
        gids = []
        for idx in range(2):
            off_x = -1.2 if idx == 0 else 1.2
            gpos = self.daemon._safe_point((pos0[0] + off_x, pos0[1], pos0[2]), clearance=0.75)
            res = self.daemon._spawn_hostile_creature(templates, gpos, tier='champion', target_level=50)
            if res:
                gid, gtpl, _ = res
                self.daemon._tune_npc_combat_ai(gid, gtpl, tier='champion', hp_override=6500, target_level=50)
                gids.append(int(gid))
        if gids:
            self.beacon_guards[echo_key] = gids
            fp_say(self.daemon, f'[ECHO TRIAL] {actor_name} challenged {echo_key} — defeat both Trial Guardians to light this Beacon!')
        else:
            self._ignite_beacon(echo_key, actor_name, via='Trial')

    def _begin_twin_ritual(self, actor_name: str):
        if len(self.lit_beacons) < 4:
            missing = [b[0] for b in self.BEACONS if b[0] not in self.lit_beacons]
            fp_say(self.daemon, f"[SHATTERED MIRROR] Sealed! Light all 4 Beacons first. Dormant: {', '.join(missing)}.")
            return False
        if self.stage != 1:
            return False
        self.stage = 2
        self.light_pad, self.dark_pad = self._compute_polarity_pads()
        lp, dp = self.light_pad, self.dark_pad
        center = self.mirror_pos or self._base()
        dur_ms = 5500
        # Visual telegraphs only on the 2 ritual pads + warning perimeter; tick resolves BOTH simultaneously.
        try:
            self.daemon._sandbox_op(
                'telegraph', 'rev_ritual_light', 'soak',
                f'{lp[0]:.2f}', f'{lp[1]:.2f}', f'{lp[2]:.2f}', '2.20', '0.0', '360.0', dur_ms, 'soak', '0.0',
            )
            self.daemon._sandbox_op(
                'telegraph', 'rev_ritual_dark', 'circle',
                f'{dp[0]:.2f}', f'{dp[1]:.2f}', f'{dp[2]:.2f}', '2.20', '0.0', '360.0', dur_ms, 'hazard', '0.0',
            )
            self.daemon._sandbox_op(
                'telegraph', 'rev_ritual_ring', 'ring',
                f'{center[0]:.2f}', f'{center[1]:.2f}', f'{center[2]:.2f}', '8.00', '0.0', '360.0', dur_ms, 'safe', '5.80',
            )
        except Exception:
            pass
        self.ritual_resolve_at = time.monotonic() + (dur_ms / 1000.0)
        fp_say(self.daemon, 
            f'[SHATTERED MIRROR RITUAL] {actor_name} struck the Mirror! Stand on BOTH pads for 5.5s: 1+ Hero in WEST CYAN Light + 1+ Hero in EAST RED Dark!'
        )
        return True

    def _probe_pad_occupancy(self, pos: tuple[float, float, float], radius: float = 2.2) -> int:
        try:
            res = self.daemon._sandbox_op(
                'aoe_resolve', 'soak',
                f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', f'{float(radius):.2f}', '0.0', '360.0', 0, 'heal', '0.0',
            )
            return int((res or {}).get('inside_count') or len((res or {}).get('inside') or ()))
        except Exception:
            return 0

    def _resolve_twin_ritual(self):
        self.ritual_resolve_at = 0.0
        self.telegraphs.clear_all()
        lp = self.light_pad or self._base()
        dp = self.dark_pad or self._base()
        l_cnt = self._probe_pad_occupancy(lp, 2.2)
        d_cnt = self._probe_pad_occupancy(dp, 2.2)
        if l_cnt < 1 or d_cnt < 1:
            self.stage = 1
            fp_say(self.daemon, 
                f'[MIRROR RITUAL FAILED (Light={l_cnt}/1, Dark={d_cnt}/1)!] Two heroes MUST hold opposite polarity pads simultaneously — interact with the Mirror to retry!'
            )
            return False
        self._remove_prop(self.mirror_id)
        self.mirror_id = None
        if hasattr(self.daemon, 'broadcast_world_event'):
            self.daemon.broadcast_world_event(
                'The Shattered Mirror in Korriban Secret Tomb has broken — DARTH REVAN & REVAN THE PRODIGAL KNIGHT awaken!',
                kind='flashpoint', phase='awake', key='revan:korriban', name='Revan',
                what='a mirror in a sealed tomb on Korriban shattered, and two Revans, one dark and one light, have woken',
            )
        self._start_stage3_twin_revans()
        return True

    def _start_stage3_twin_revans(self):
        lp, dp = self.light_pad or self._base(), self.dark_pad or self._base()
        self.stage = 3
        self.twin_active = True
        self._twins_seen_live = False
        self.reborn_active = False
        self.twin_cadence.reset(initial_delay=4.5)
        self.next_balance_at = time.monotonic() + 6.0
        self.mech_seq = 0
        self.pylon_ids = []
        pcount = max(4, len(self.daemon._active_guest_names))
        twin_hp = 30000

        dark_pos = self.daemon._safe_point((dp[0], dp[1], dp[2]), clearance=0.95)
        light_pos = self.daemon._safe_point((lp[0], lp[1], lp[2]), clearance=0.95)
        dres = self.daemon._spawn_hostile_creature(
            ('revan_fake', 'n_darthrevan', 'n_darthrevan002', 'g_darkjedi005'),
            dark_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        lres = self.daemon._spawn_hostile_creature(
            ('n_jedicounm001', 'n_jedicounm', 'n_jedimemm', 'g_darkjedi005'),
            light_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        if dres:
            dcid, dtpl, _ = dres
            self.dark_revan_id = int(dcid)
            self.daemon._tune_npc_combat_ai(self.dark_revan_id, dtpl, tier='raid_boss', hp_override=twin_hp, player_count=pcount, target_level=50)
        if lres:
            lcid, ltpl, _ = lres
            self.light_revan_id = int(lcid)
            self.daemon._tune_npc_combat_ai(self.light_revan_id, ltpl, tier='raid_boss', hp_override=twin_hp, player_count=pcount, target_level=50)
        self.boss_id = self.dark_revan_id or self.light_revan_id
        if self.boss_id:
            self.daemon.boss = dict(
                name='Twin Revans (Lv 50)',
                tpl='revan_fake',
                add_tpl='g_darkpc',
                xp=15000,
                credits=12000,
                anchor=dark_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=twin_hp,
                base_maxhp=twin_hp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=False,
                ward_triggered=False,
                ward_hp_floor=twin_hp,
                ward_last_hp=twin_hp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id, 'revan_fake', tier='raid_boss',
                custom_text='Darkness and Light torn apart — burn both halves together or be unmade!',
                sound_entry=11, style=2, duration=4.5,
            )
        fp_say(self.daemon, 
            '[TWIN REVANS — PHASE 1: SPLIT SOUL!] DARTH REVAN (Dark Lord) & REVAN THE PRODIGAL KNIGHT (Light Master) appear! Keep their HP within 20%!'
        )

    def _trigger_convergence_reborn(self, dark_obj, light_obj):
        center = self.mirror_pos or self._base()
        for tid in (self.dark_revan_id, self.light_revan_id):
            if tid:
                try:
                    self.daemon._sandbox_op('vfx', 4004, int(tid))
                except Exception:
                    pass
                self._remove_prop(tid)
        self.dark_revan_id = None
        self.light_revan_id = None
        self.twin_active = False
        self.reborn_active = True
        self.telegraphs.clear_all()
        self.cadence.reset(initial_delay=3.5)

        pcount = max(4, len(self.daemon._active_guest_names))
        boss_pos = self.daemon._safe_point(center, clearance=0.95)
        for off_y, role, name, plc_app in (
            (-2.8, 'fp_rev_light', 'Revan Light Resonance Pylon', 107),
            (2.8, 'fp_rev_dark', 'Revan Dark Crucible Pylon', 93),
        ):
            pid = self._spawn_term(plc_app, f'mmo_{role}', role, (boss_pos[0], boss_pos[1] + off_y, boss_pos[2]), name)
            if pid:
                self.pylon_ids.append(int(pid))
        res = self.daemon._spawn_hostile_creature(
            ('n_darthrevan002', 'revan_fake', 'g_darkjedi005'),
            boss_pos, boss_buff=True, tier='raid_boss', player_count=pcount, target_level=50,
        )
        if res:
            cid, tpl, _ = res
            self.reborn_id = int(cid)
            self.boss_id = int(cid)
            maxhp = self._tune_layered_boss(self.boss_id, tpl, 42000, pcount, target_level=50)
            self.daemon.boss = dict(
                name='Revan Reborn (Lv 50 Apex)',
                tpl=tpl,
                add_tpl='g_darkpc',
                xp=15000,
                credits=12000,
                anchor=boss_pos,
                id=self.boss_id,
                phase=3,
                total_phases=4,
                maxhp=maxhp,
                base_maxhp=maxhp,
                scaled_players=pcount,
                dead_until=1e12,
                ward_active=True,
                ward_triggered=True,
                ward_hp_floor=maxhp,
                ward_last_hp=maxhp,
                ward_guards=set(),
                ward_vulnerable_until=0.0,
                flashpoint_managed=True,
            )
            self.daemon._send_npc_bark(
                self.boss_id, tpl, tier='raid_boss',
                custom_text='Light and Dark converge once more — I am Revan Reborn!',
                sound_entry=11, style=2, duration=4.5,
            )
        if hasattr(self.daemon, 'broadcast_world_event'):
            self.daemon.broadcast_world_event(
                'Both halves of Revan have converged — REVAN REBORN walks in Korriban Secret Tomb!',
                kind='flashpoint', phase='fighting', key='revan:korriban', name='Revan Reborn',
                what='both halves of Revan have become one; Revan Reborn walks the sealed tomb on Korriban')
        fp_say(self.daemon, 
            '[PHASE 2 — CONVERGENCE!] REVAN REBORN merges Light & Dark! Shatter his Ward at the Resonance Pylons & survive Dual-Force telegraphs!'
        )

    def _activate_pylon(self, actor_name: str, target_id: int, light: bool):
        if self.stage != 3 or target_id not in self.pylon_ids:
            return
        self.pylon_ids.remove(target_id)
        self._remove_prop(target_id)
        if self.daemon.boss:
            self.daemon.boss['ward_active'] = False
            self.daemon.boss['ward_vulnerable_until'] = time.monotonic() + 12.0
            self.daemon.wards_shattered += 1
        if self.boss_id:
            try:
                self.daemon._sandbox_op('vfx', 4004, int(self.boss_id))
            except Exception:
                pass
            self.daemon._apply_npc_damage(self.boss_id, 3500)
        pol = 'Light' if light else 'Dark'
        fp_say(self.daemon, f"[REVAN PYLON] {actor_name} harmonized the {pol} Resonance Pylon (-3500 dmg & Force Ward SHATTERED)!")

    def _cleanup_all_encounter_entities(self):
        for pid in list(self.beacon_props.values()):
            self._despawn_entity(pid)
        for gids in list(self.beacon_guards.values()):
            for gid in gids:
                self._despawn_entity(gid)
        for pid in list(self.pylon_ids):
            self._despawn_entity(pid)
        for eid in (self.mirror_id, self.dark_revan_id, self.light_revan_id, self.reborn_id):
            self._despawn_entity(eid)
        self.beacon_props.clear()
        self.beacon_guards.clear()
        self.lit_beacons.clear()
        self.mirror_id = None
        self.mirror_pos = None
        self.light_pad = None
        self.dark_pad = None
        self.ritual_resolve_at = 0.0
        self.dark_revan_id = None
        self.light_revan_id = None
        self.reborn_id = None
        self.twin_active = False
        self._twins_seen_live = False
        self.reborn_active = False
        self.twin_cadence.reset(initial_delay=4.5)
        self.cadence.reset(initial_delay=3.5)
        self.next_balance_at = 0.0
        self.mech_seq = 0
        self.pylon_ids.clear()
        super()._cleanup_all_encounter_entities()

    def _run_twin_revan_telegraphs(self, bpos, ppts, d_dead: bool, now: float):
        if not ppts:
            return
        pred = (lambda a: a.key != 'twin_dark') if d_dead else None
        act = self.twin_cadence.tick(now, len(ppts), predicate=pred)
        if act is None:
            return
        tname, tpos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        cost_note = f'(cost {act.cost}, {self.twin_cadence.points}/{self.twin_cadence.max_points} pts left)'
        if act.key == 'twin_dark' and not d_dead:
            self.telegraphs.spawn(
                self.telegraphs.next_id('twin_dark'),
                'circle', tpos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=520, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] DARTH REVAN casts DARK STORM on {tname} — evacuate! {cost_note}')
        else:
            soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.0, float(bpos[1]), float(bpos[2])), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('twin_light_ring'),
                'ring', bpos, act.radius, inner_radius=act.inner_radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=480, label=act.name, now=now, cost=act.cost,
            )
            self.telegraphs.spawn(
                self.telegraphs.next_id('twin_light_soak'),
                'soak', soak_pos, 2.8, dur_ms=act.dur_ms, color_kind='soak',
                effect_kind='heal', amount=350, min_soak=act.min_soak, strict_multiplayer=act.strict_multiplayer,
                on_soak_pass=lambda *_a: fp_say(self.daemon, '[LIGHT RESONANCE!] Party stabilized the Prodigal Light!'),
                on_soak_fail=self._soak_punish_callback('Twin Revans', bpos[0], bpos[1], bpos[2], 540, 0),
                label='Prodigal Resonance', now=now, cost=1,
            )
            fp_say(self.daemon, f'[MECHANIC] BLINDING LIGHT SURGE! 2+ players soak Cyan center! {cost_note}')

    def _run_reborn_telegraphs(self, bpos, ppts, now: float):
        if not ppts:
            return
        act = self.cadence.tick(now, len(ppts))
        if act is None:
            return
        tname, tpos = ppts[self.mech_seq % len(ppts)]
        self.mech_seq += 1
        cost_note = f'(cost {act.cost}, {self.cadence.points}/{self.cadence.max_points} pts left)'
        if act.key == 'reb_storm':
            self.telegraphs.spawn(
                self.telegraphs.next_id('reb_storm'),
                'circle', tpos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=580, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] REVAN FORCE STORM beneath {tname} — evacuate! {cost_note}')
        elif act.key == 'reb_arc':
            ang = self._aim_deg(bpos, tpos)
            self.telegraphs.spawn(
                self.telegraphs.next_id('reb_arc'),
                'cone', bpos, act.radius, facing_deg=ang, arc_deg=act.arc_deg, dur_ms=act.dur_ms,
                color_kind=act.color_kind, effect_kind=act.effect_kind, amount=620, label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] REBORN SABER ARC — clear the front cone! {cost_note}')
        else:
            soak_pos = self.daemon._safe_point((float(bpos[0]) - 2.4, float(bpos[1]), float(bpos[2])), clearance=0.6)
            self.telegraphs.spawn(
                self.telegraphs.next_id('reb_soak'),
                'soak', soak_pos, act.radius, dur_ms=act.dur_ms, color_kind=act.color_kind,
                effect_kind=act.effect_kind, amount=400, min_soak=act.min_soak, strict_multiplayer=act.strict_multiplayer,
                on_soak_pass=self._soak_shatter_callback('Revan Reborn'),
                on_soak_fail=self._soak_punish_callback('Revan Reborn', bpos[0], bpos[1], bpos[2], 650, 2500),
                label=act.name, now=now, cost=act.cost,
            )
            fp_say(self.daemon, f'[MECHANIC] UNITY CRUCIBLE! 2+ players soak the Cyan Seal! {cost_note}')

    def _finish_flashpoint(self, clients):
        for pid in list(self.pylon_ids):
            self._remove_prop(pid)
        self.pylon_ids.clear()
        for tid in (*self.beacon_props.values(), self.mirror_id):
            if tid:
                self._remove_prop(tid)
        self.beacon_props.clear()
        self.mirror_id = None
        if hasattr(self.daemon, 'broadcast_world_event'):
            self.daemon.broadcast_world_event(
                'REVAN REBORN has been conquered by the Alliance in Korriban Secret Tomb!',
                kind='flashpoint', phase='fallen', key='revan:korriban', name='Revan Reborn',
                what='Revan Reborn was brought down in the sealed tomb on Korriban')
        self._finish_operation(
            clients,
            xp=15000,
            credits=12000,
            announcement='[APEX CRUCIBLE CLEARED!] Revan Reborn defeated!',
            is_raid=True,
            encounter_key='raid_revan',
        )

    def handle_interact(self, client_entry, cid: int, pname: str, role: str, target_id: int) -> bool:
        if role in self.BEACON_BY_ROLE and self.stage == 1:
            echo_key, _r, label, _off, tpls = self.BEACON_BY_ROLE[role]
            if echo_key in self.lit_beacons:
                return True
            try:
                net_clients = (self.daemon.host.state('netstatus') or {}).get('clients') or ()
            except Exception:
                net_clients = ()
            holder = self._shard_holds_echo(echo_key, pname, net_clients)
            rows = []
            cbs = []
            if holder:
                rows.append(f"1. Channel {holder}'s {echo_key} Echo -> Light Beacon")
                cbs.append(lambda ek=echo_key, p=pname: self._ignite_beacon(ek, p, via=f"{holder}'s Echo"))
                rows.append('2. Summon Echo Trial Guardians Instead')
                cbs.append(lambda ek=echo_key, rl=role, p=pname, t=tpls: self._summon_beacon_trial(ek, rl, p, t))
                msg = f'{label}\n\n{holder} holds this Galaxy Echo!\nLight immediately or fight Trial Guardians:'
            else:
                rows.append('1. Summon Echo Trial Guardians (Defeat to Light)')
                cbs.append(lambda ek=echo_key, rl=role, p=pname, t=tpls: self._summon_beacon_trial(ek, rl, p, t))
                rows.append('2. Close')
                cbs.append(lambda: None)
                msg = f'{label}\n\nNo party member carries the {echo_key} Echo yet.\nDefeat the Trial Guardians to force this Beacon awake:'
            spec = {
                'button': 'Echo Beacon',
                'title': label[:38],
                'text': msg,
                'rows': rows,
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, cbs)
            return True

        if role == 'fp_rev_mirror' and self.stage == 1:
            missing = [b[0] for b in self.BEACONS if b[0] not in self.lit_beacons]
            if missing:
                fp_say(self.daemon, f"[SHATTERED MIRROR] Light all 4 Galaxy Echo Beacons first! Dormant: {', '.join(missing)}.")
                spec = {
                    'button': 'Shattered Mirror',
                    'title': 'SHATTERED MIRROR SHRINE',
                    'text': f"Lit: {len(self.lit_beacons)}/4 Beacons.\nDormant: {', '.join(missing)}.\n\nIgnite all 4 Beacons to begin the Twin Polarity Ritual.",
                    'rows': ['1. Acknowledge'],
                    'back': 'Close',
                }
                self.daemon.send_remote_menu(cid, spec, [lambda: None])
                return True
            spec = {
                'button': 'Shattered Mirror',
                'title': 'SHATTERED MIRROR RITUAL',
                'text': 'All 4 Echoes burn bright!\n\nOccupy BOTH West Cyan Light & East Red Dark Pads together for 5.5s to summon Both Revans:',
                'rows': ['1. Strike Mirror -> Begin Twin Ritual', '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._begin_twin_ritual(pname), lambda: None])
            return True

        if role in ('fp_rev_light', 'fp_rev_dark') and self.stage == 3 and target_id in self.pylon_ids:
            light = role == 'fp_rev_light'
            spec = {
                'button': 'Revan Pylon',
                'title': 'REVAN FORCE RESONANCE',
                'text': f"Channel {'Light' if light else 'Dark'} Force through this Star Map pylon to shatter Revan's Ward?",
                'rows': ["1. Shatter Revan's Ward (-3500 HP)", '2. Cancel'],
                'back': 'Close',
            }
            self.daemon.send_remote_menu(cid, spec, [lambda: self._activate_pylon(pname, target_id, light), lambda: None])
            return True
        return False

    def _check_twin_balance(self, dark_obj: dict, light_obj: dict, now: float):
        if now < self.next_balance_at:
            return
        d_mhp = max(1, int(dark_obj.get('maxhp') or 1))
        l_mhp = max(1, int(light_obj.get('maxhp') or 1))
        d_pct = float(dark_obj.get('hp') or 0) / d_mhp
        l_pct = float(light_obj.get('hp') or 0) / l_mhp
        if abs(d_pct - l_pct) <= 0.20:
            return
        self.next_balance_at = now + 12.0
        weak_id, weak_obj, weak_mhp, weak_lbl = (
            (self.dark_revan_id, dark_obj, d_mhp, 'Darth Revan')
            if d_pct < l_pct
            else (self.light_revan_id, light_obj, l_mhp, 'Revan the Prodigal Knight')
        )
        new_hp = min(weak_mhp, int(weak_obj.get('hp') or 0) + 2500)
        if weak_id:
            try:
                self.daemon._sandbox_op('sethp', int(weak_id), int(new_hp))
            except Exception:
                pass
            weak_obj['hp'] = new_hp
        center = self.mirror_pos or self._base()
        try:
            self.daemon._sandbox_op(
                'aoe_resolve', 'circle',
                f'{center[0]:.2f}', f'{center[1]:.2f}', f'{center[2]:.2f}', '40.0', '0.0', '360.0', 320, 'damage', '0.0',
            )
        except Exception:
            pass
        fp_say(self.daemon, 
            f'[FRACTURED BALANCE!] Twin HP diverged ({int(d_pct*100)}% vs {int(l_pct*100)}%)! Force Equalization healed {weak_lbl} (+2500) & shocked raid!'
        )

    def tick(self, by_id: dict, clients: list, now: float):
        if self._check_party_wipe(by_id, clients, now):
            return
        if self.stage == 1:
            self.telegraphs.tick(now, clients)
            for ekey, gids in list(self.beacon_guards.items()):
                alive = [gid for gid in gids if gid in by_id and not (by_id[gid] or {}).get('dead')]
                if gids and not alive:
                    self._ignite_beacon(ekey, 'Party', via='Echo Trial')
            return
        if self.stage == 2:
            if self.ritual_resolve_at > 0.0 and now >= self.ritual_resolve_at:
                self._resolve_twin_ritual()
            return
        if self.stage == 3:
            if self.twin_active:
                self.telegraphs.tick(now, clients)
                dobj = by_id.get(self.dark_revan_id) if self.dark_revan_id else None
                lobj = by_id.get(self.light_revan_id) if self.light_revan_id else None
                if dobj is not None and not dobj.get('dead') and lobj is not None and not lobj.get('dead'):
                    self._twins_seen_live = True
                if dobj is not None and lobj is not None:
                    d_dead = bool(dobj.get('dead'))
                    l_dead = bool(lobj.get('dead'))
                    d_pct = 0.0 if d_dead else float(dobj.get('hp') or 0) / max(1, int(dobj.get('maxhp') or 1))
                    l_pct = 0.0 if l_dead else float(lobj.get('hp') or 0) / max(1, int(lobj.get('maxhp') or 1))
                    if (d_pct <= 0.25 and l_pct <= 0.25) or (self._twins_seen_live and ((d_dead and l_pct <= 0.35) or (l_dead and d_pct <= 0.35))):
                        self._trigger_convergence_reborn(dobj, lobj)
                        return
                    if not d_dead and not l_dead:
                        self._check_twin_balance(dobj, lobj, now)
                else:
                    d_dead = dobj is None or bool(dobj.get('dead'))
                    l_dead = lobj is None or bool(lobj.get('dead'))
                ppts = self._player_positions(clients, by_id)
                bpos = (dobj or lobj or {}).get('position') or self.mirror_pos or self._base()
                self._run_twin_revan_telegraphs(bpos, ppts, d_dead, now)
                return
            if self.reborn_active:
                bid = self.boss_id or (self.daemon.boss or {}).get('id')
                bobj = by_id.get(bid) if bid else None
                if bid is not None and bobj is not None and not bobj.get('dead') and self.daemon.boss:
                    bpos = bobj.get('position') or self.daemon.boss.get('anchor') or self._base()
                    ppts = self._player_positions(clients, by_id)
                    self._run_reborn_telegraphs(bpos, ppts, now)
                super().tick(by_id, clients, now)


def create_encounter_manager(daemon):
    zid = str(getattr(getattr(daemon, 'zone', None), 'zone_id', '') or '').strip().lower()
    if zid == 'raid_leviathan':
        return LeviathanRaidEncounterManager(daemon)
    if zid == 'raid_star_forge':
        return StarForgeRaidEncounterManager(daemon)
    if zid == 'raid_ravager':
        return RavagerRaidEncounterManager(daemon)
    if zid == 'raid_trayus':
        return TrayusCoreRaidEncounterManager(daemon)
    if zid == 'raid_revan':
        return RevanApexRaidEncounterManager(daemon)
    return FlashpointEncounterManager(daemon)
