"""The recurring Krayt Dragon raid in the Dune Sea (`EVENT-2`, Phase 1).

Ken's picks (2026-12-10): a level-50 raid built for 8 players, tuned for 4-12 and open to 32, with
gear materials only at level 45+, fought as "Sand Swimmer" in three phases. This module runs the hunt
on the Dune Sea shard (`tat_m18aa`):

- Schedule: a hunt opens every `krayt_hunt_interval_sec` (default 14,400 s) plus or minus 20%, with
  galaxy-wide alerts 15, 5 and 1 minutes before. The window lasts `krayt_hunt_window_sec` (1,800 s);
  the krayt surfaces once a player is in the Dune Sea, and a window nobody enters is skipped.
- Hide layers: 22,500 HP per player in layers of 30,000 (3 to 24 layers). While layers remain the
  engine keeps it at 1 HP (`min_one_hp`) and the host refills the next layer (`sethp`).
- Phase 1 kit: Bite (tank, venom), Tail Sweep (rear cone, push), Poisonous Saliva (telegraphed cone,
  venom) and Frightful Presence.
- GEARCHECK-1 (#270, `boss_gear_checks`, on by default): Frightful Presence is the Terror check and Venom
  Deluge the Toxin check (`boss_checks.py`). Each is warned 3 s ahead; anyone without the crafted ward dies.
  With checks off, Frightful Presence is a Will save or Frightened, and one save makes a player immune.
  P3 below 30%: Frenzy (+10% damage every 30 s), faster Tail Sweep and Saliva, a wraid swarm at 15%.
  P2's dives and the RAID-3 legendary actions come in Phase 2; until then P2 keeps P1's kit.
- Wipes never reset it. With no hunter within 60 m for 60 s it returns to its lair and only the
  current layer refills. When the window ends unkilled it escapes and nobody is rewarded.
- Rewards are personal (`mmo_raids.award_krayt_hunt_rewards`).

Damage figures are starting shares of each player's max HP; Phase 1's live hunt measures and tunes them.
"""
from __future__ import annotations

import math
import random
import time

from . import boss_checks as checks_mod, flashpoint as flashpoint_mod, mmo_raids as raids_mod
from .mmo_server import admission


KRAYT_ZONE_ID = 'tat_m18aa'
KRAYT_TEMPLATE = 'g_kraytdragon01'
KRAYT_NAME = 'Elder Krayt Matriarch'


def _names(names) -> str:
    names = [str(n) for n in names]
    return names[0] if len(names) == 1 else ', '.join(names[:-1]) + ' and ' + names[-1] if names else ''
ADD_TEMPLATE = 'g_wraid01'

DEFAULT_INTERVAL_SEC = 14400
INTERVAL_JITTER = 0.20
ALERT_LEADS_SEC = (900, 300, 60)
DEFAULT_WINDOW_SEC = 1800
RCON_LEAD_SEC = 900

LAYER_HP = 30000
HP_PER_PLAYER = 22500
MIN_LAYERS = 3
MAX_LAYERS = 24
TARGET_LEVEL = 50
AB_BONUS = 6
AC_BONUS = 3
DEFAULT_FEAR_DC = 35  # COMBAT-2's 10 + level // 2 at level 50
VENOM_DC = 99  # no save: cures and antidotes are the counter

ENGAGE_RADIUS_M = 40.0
LEASH_RADIUS_M = 60.0
LEASH_SEC = 60.0
P2_AT = 0.65
P3_AT = 0.30
SWARM_AT = 0.15
FRENZY_EVERY_SEC = 30.0
FRENZY_STEP = 0.10
MAX_SWARM = 8

BITE_SHARE = 0.18
BITE_EVERY_SEC = 8.0
TAIL_SHARE = 0.25
TAIL_EVERY_SEC = 15.0
TAIL_EVERY_P3_SEC = 10.0
TAIL_RADIUS_M = 8.0
TAIL_ARC_DEG = 120.0
TAIL_PUSH_M = 6.0
TAIL_WINDUP_MS = 1200
SALIVA_SHARE = 0.60
SALIVA_RADIUS_M = 27.0
SALIVA_ARC_DEG = 53.0
SALIVA_WINDUP_MS = 3200
SALIVA_EVERY_SEC = (18.0, 24.0)
SALIVA_EVERY_P3_SEC = (12.0, 16.0)
FEAR_RADIUS_M = 36.0
FEAR_SECONDS = 30
DELUGE_RADIUS_M = 30.0
DELUGE_SHARE = 0.10  # what protected players take
DELUGE_FIRST_SEC = 30.0
DELUGE_EVERY_SEC = (55.0, 70.0)
DELUGE_EVERY_P3_SEC = (40.0, 50.0)
THREAT_WARNING = ('old hunters warn that its roar breaks anyone without a steadfast core, '
                  'and its venom drowns anyone without an antitoxin filter')

REFERENCE_HP = 600  # a level-50 character's HP when nobody's can be read


def layers_for(players: int) -> int:
    """Hide layers for `players` engaged: 22,500 HP each in layers of 30,000, from 3 to 24."""
    want = math.ceil(HP_PER_PLAYER * max(0, int(players)) / LAYER_HP)
    return max(MIN_LAYERS, min(MAX_LAYERS, want))


def remaining_fraction(layers_total: int, layers_left: int, hp: int) -> float:
    """Share of the krayt's whole HP left: full layers still to come plus the current layer."""
    total = max(1, int(layers_total)) * LAYER_HP
    left = max(0, int(layers_left) - 1) * LAYER_HP + max(0, min(LAYER_HP, int(hp)))
    return left / total


def phase_for(fraction: float) -> int:
    if fraction > P2_AT:
        return 1
    if fraction > P3_AT:
        return 2
    return 3


def rear_cone_deg(facing_rad: float) -> float:
    """Direction behind a creature, in aoe_resolve degrees (0 = +x). KotOR facing 0 looks along +y."""
    return (math.degrees(float(facing_rad)) - 90.0) % 360.0


def manages_zone(daemon) -> bool:
    zone = getattr(daemon, 'zone', None)
    cfg = getattr(daemon, 'config', None)
    interval = int(getattr(cfg, 'krayt_hunt_interval_sec', DEFAULT_INTERVAL_SEC) or 0)
    return getattr(zone, 'zone_id', None) == KRAYT_ZONE_ID and interval > 0


class KraytHuntManager:
    """Schedule and fight state of the Dune Sea's krayt hunt. One hunt at a time per shard."""

    def __init__(self, rng: random.Random | None = None):
        self.rng = rng or random.Random()
        self.next_open_at: float | None = None
        self.alerts_sent: set[int] = set()
        self.hunt: dict | None = None
        self.hunts_completed = 0
        self.telegraphs = None
        self._last_clients: list = []
        self._last_now = 0.0
        self.last_check: dict | None = None  # the last gear check's result, for harnesses and admins

    # ----- schedule -------------------------------------------------------------------------

    def _interval(self, daemon) -> float:
        cfg = getattr(daemon, 'config', None)
        return float(getattr(cfg, 'krayt_hunt_interval_sec', DEFAULT_INTERVAL_SEC) or 0)

    def _window(self, daemon) -> float:
        cfg = getattr(daemon, 'config', None)
        return float(getattr(cfg, 'krayt_hunt_window_sec', DEFAULT_WINDOW_SEC) or DEFAULT_WINDOW_SEC)

    def _schedule_next(self, daemon, now: float) -> None:
        interval = self._interval(daemon)
        jitter = 1.0 + INTERVAL_JITTER * (2.0 * self.rng.random() - 1.0)
        self.next_open_at = now + interval * jitter
        self.alerts_sent = set()

    def _broadcast(self, daemon, text: str, *, phase: str = 'stirring', what: str = '', pos=None) -> None:
        """News of the hunt (GUIDE-4): tremors and talk on Tatooine, a call to hunters nearby; the raw line for admins."""
        if not getattr(self, '_news_key', None):
            # One piece of news per hunt, from the first tremor to its end, so each hunt is news again.
            self._news_key = f'krayt:{int(time.time())}:{self.hunts_completed}'
        key = self._news_key
        if phase in ('fallen', 'gone', 'called_off'):
            self._news_key = None
        if hasattr(daemon, 'world_event'):
            daemon.world_event('krayt', phase=phase, what=what or text, zone_id=KRAYT_ZONE_ID, key=key,
                               name=f'the {KRAYT_NAME}', pos=pos, admin_line=text)
        elif hasattr(daemon, '_log_admin'):
            daemon._log_admin(text)

    def _say(self, daemon, text: str) -> None:
        if hasattr(daemon, '_say'):
            daemon._say(text)

    def _callout(self, daemon, seen: str, admin: str = '') -> None:
        """A fight callout (#268): players hear what they see, in plain words; admins also get the raw line with its
        numbers."""
        self._say(daemon, seen)
        if admin and hasattr(daemon, '_log_admin'):
            daemon._log_admin(admin)

    def _op(self, daemon, *args):
        try:
            return daemon._sandbox_op(*args)
        except RuntimeError:
            return None

    def start_hunt(self, daemon, *, reason: str = 'rcon', now: float | None = None, lead_sec: float = RCON_LEAD_SEC) -> tuple[bool, str]:
        """Open a hunt `lead_sec` from now (alerts follow at 15, 5 and 1 min). Refused while one runs."""
        ts = float(time.monotonic() if now is None else now)
        if getattr(getattr(daemon, 'zone', None), 'zone_id', None) != KRAYT_ZONE_ID:
            return False, f'The krayt hunt runs only in the Dune Sea ({KRAYT_ZONE_ID}).'
        if self.hunt is not None:
            return False, f"A krayt hunt is already {self.hunt['stage']}."
        self.next_open_at = ts + max(0.0, float(lead_sec))
        self.alerts_sent = {lead for lead in ALERT_LEADS_SEC if lead > lead_sec}
        self._reason = reason
        mins = int(round(max(0.0, float(lead_sec)) / 60.0))
        return True, f'[KRAYT HUNT] Hunt scheduled ({reason}): the {KRAYT_NAME} surfaces in ~{mins} min.'

    # ----- lifecycle ------------------------------------------------------------------------

    def _open(self, daemon, now: float) -> None:
        self.hunt = dict(
            stage='open',
            opened_at=now,
            window_ends_at=now + self._window(daemon),
            reason=getattr(self, '_reason', 'scheduled'),
            krayt_id=0,
            layers_total=0,
            layers_left=0,
            hp=LAYER_HP,
            phase=1,
            participants=set(),
            fear_immune=set(),
            frenzy_stacks=0,
            next_frenzy_at=0.0,
            next_bite_at=0.0,
            next_tail_at=0.0,
            next_saliva_at=0.0,
            next_deluge_at=0.0,
            swarm_done=False,
            pulled=False,
            last_near_at=now,
            missing_steps=0,
            add_ids=[],
            anchor=None,
            last_pos=None,
        )
        self._reason = 'scheduled'
        self.next_open_at = None
        self._broadcast(
            daemon,
            f"[KRAYT HUNT] The {KRAYT_NAME} stirs beneath the Dune Sea! The hunt is open for "
            f"{int(self._window(daemon) // 60)} min - it surfaces when hunters arrive. Level 45+ for gear materials.",
            phase='open',
            what=(f"the {KRAYT_NAME} is stirring just under the Dune Sea and will rise when hunters come close; only "
                  f"the most seasoned hunters stand a chance against it, and a krayt pearl is worth a fortune"),
        )

    def _anchor(self, daemon):
        boss = getattr(daemon, 'boss', None) or {}
        pt = boss.get('anchor')
        if isinstance(pt, (list, tuple)) and len(pt) >= 3:
            return tuple(float(v) for v in pt[:3])
        hub = (getattr(daemon, 'districts', None) or {}).get('hub_plaza') or (0.0, 0.0, 0.0)
        return (float(hub[0]) + 60.0, float(hub[1]) + 30.0, float(hub[2] if len(hub) >= 3 else 0.0))

    def _dmg_mult(self, daemon, frenzy_stacks: int = 0) -> float:
        cfg = getattr(daemon, 'config', None)
        base = float(getattr(cfg, 'krayt_damage_multiplier', 1.0) or 1.0)
        return max(0.25, min(5.0, base * (1.0 + FRENZY_STEP * max(0, int(frenzy_stacks)))))

    def _spawn_krayt(self, daemon, pos, layer_hp: int, *, min_one: bool, frenzy_stacks: int = 0) -> int:
        res = self._op(daemon, 'spawn', KRAYT_TEMPLATE, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}', 1, 0)
        kid = int((res or {}).get('id') or 0)
        if kid <= 0:
            return 0
        # tune_npc caps a creature at 30,000 HP: one hide layer.
        self._op(
            daemon, 'tune_npc', kid, LAYER_HP, 0, 'raid_boss', '-', '-', TARGET_LEVEL,
            f'{self._dmg_mult(daemon, frenzy_stacks):.3f}', AB_BONUS, AC_BONUS,
        )
        self._op(daemon, 'sethp', kid, int(max(1, min(LAYER_HP, layer_hp))))
        self._op(daemon, 'min_one_hp', kid, 1 if min_one else 0)
        try:
            daemon._sandbox_op('npc_bark', kid, 11, 2, '4.5', f'The {KRAYT_NAME} erupts from the sand!')
        except (RuntimeError, AttributeError):
            pass
        return kid

    def _surface(self, daemon, clients, now: float) -> bool:
        hunt = self.hunt
        boss = getattr(daemon, 'boss', None)
        if isinstance(boss, dict) and boss.get('id') is not None:
            self._op(daemon, 'remove_object', int(boss['id']))
            boss['id'] = None
        anchor = self._anchor(daemon)
        layers = layers_for(len(clients or ()))
        kid = self._spawn_krayt(daemon, anchor, LAYER_HP, min_one=layers > 1)
        if kid <= 0:
            return False
        hunt.update(
            stage='fight',
            krayt_id=kid,
            layers_total=layers,
            layers_left=layers,
            hp=LAYER_HP,
            anchor=list(anchor),
            last_pos=list(anchor),
            last_near_at=now,
            next_bite_at=now + BITE_EVERY_SEC,
            next_tail_at=now + TAIL_EVERY_SEC,
            next_saliva_at=now + self.rng.uniform(*SALIVA_EVERY_SEC),
            next_deluge_at=0.0,
        )
        self._broadcast(
            daemon,
            f"[KRAYT HUNT] The {KRAYT_NAME} has surfaced in the Dune Sea at ({anchor[0]:.0f}, {anchor[1]:.0f})! "
            f"{layers} hide layers ({layers * LAYER_HP:,} HP).",
            phase='surfaced', what=f'the {KRAYT_NAME} has broken the surface of the Dune Sea and hunters are on it',
            pos=anchor,
        )
        return True

    def _remove(self, daemon, hunt: dict) -> None:
        if self.telegraphs is not None:
            self.telegraphs.clear_all()
        for oid in [hunt.get('krayt_id')] + list(hunt.get('add_ids') or ()):
            if int(oid or 0) > 0:
                self._op(daemon, 'remove_object', int(oid))
        hunt['krayt_id'] = 0
        hunt['add_ids'] = []

    def stop(self, daemon, *, now: float | None = None, reason: str = 'stopped') -> bool:
        """End the hunt with no rewards and nothing left behind. False when none was running."""
        if self.hunt is None:
            return False
        self._remove(daemon, self.hunt)
        self.hunt = None
        self._schedule_next(daemon, float(time.monotonic() if now is None else now))
        self._broadcast(daemon, f'[KRAYT HUNT] Hunt {reason}. No rewards.', phase='called_off',
                        what=f'the {KRAYT_NAME} sank back under the Dune Sea before anyone could reach it')
        return True

    def cleanup(self, daemon) -> bool:
        """Shard shutdown: remove the krayt and its adds, reward nobody."""
        if self.hunt is None:
            return False
        self._remove(daemon, self.hunt)
        self.hunt = None
        return True

    # ----- the fight ------------------------------------------------------------------------

    @staticmethod
    def _client_name(c) -> str:
        g = c.get('guest') or {}
        return str(g.get('name') or c.get('name') or '').strip()

    @staticmethod
    def _client_gid(c) -> int:
        try:
            return int((c.get('guest') or {}).get('id') or 0)
        except (TypeError, ValueError):
            return 0

    def _player_pos(self, c, by_id):
        gid = self._client_gid(c)
        obj = (by_id or {}).get(gid) or {}
        pos = obj.get('pos') or (c.get('guest') or {}).get('position')
        if isinstance(pos, (list, tuple)) and len(pos) >= 3:
            return tuple(float(v) for v in pos[:3])
        return None

    def _player_maxhp(self, c, by_id) -> int:
        obj = (by_id or {}).get(self._client_gid(c)) or {}
        return int(obj.get('maxhp') or (c.get('guest') or {}).get('maxhp') or REFERENCE_HP)

    def _engaged(self, clients, by_id, kpos, radius):
        out = []
        for c in clients or ():
            pos = self._player_pos(c, by_id)
            name = self._client_name(c)
            obj = (by_id or {}).get(self._client_gid(c)) or {}
            if not name or pos is None or obj.get('dead'):
                continue
            if math.dist(pos[:2], kpos[:2]) <= radius:
                out.append((name, c, pos))
        return out

    def _reference_hp(self, engaged, by_id) -> int:
        hps = sorted(self._player_maxhp(c, by_id) for _, c, _ in engaged)
        if not hps:
            return REFERENCE_HP
        return max(100, min(2000, hps[len(hps) // 2]))

    def _aoe(self, daemon, shape, pos, radius, facing, arc, amount, effect):
        return self._op(
            daemon, 'aoe_resolve', shape, f'{pos[0]:.2f}', f'{pos[1]:.2f}', f'{pos[2]:.2f}',
            f'{float(radius):.2f}', f'{float(facing):.1f}', f'{float(arc):.1f}', int(amount), effect,
        ) or {}

    @staticmethod
    def _gear_checks(daemon) -> bool:
        return checks_mod.enabled(daemon)

    def _gid_by_name(self, clients) -> dict:
        return {self._client_name(c): self._client_gid(c) for c in (clients or ()) if self._client_name(c)}

    def _gear_check(self, daemon, key, label, kpos, radius, amount, warning, now) -> None:
        """A lethal check (GEARCHECK-1): warn now, mark the ground, and after 3 s kill everyone it leaves
        unprotected."""
        if self.telegraphs is None:
            self.telegraphs = flashpoint_mod.RaidTelegraphEngine(daemon)

        def done(result):
            self.last_check = result
        checks_mod.start_check(
            self.telegraphs, key=key, boss=KRAYT_NAME, label=label, pos=kpos, radius=radius, warning=warning, now=now,
            sandbox_op=lambda *a: self._op_raise(daemon, *a), clients_fn=lambda: self._last_clients,
            callout=lambda seen, raw: self._callout(daemon, seen, raw), amount=amount,
            killed_phrase={'terror': 'The roar breaks', 'toxin': 'The venom drowns'}.get(key, ''), on_result=done,
            tag=f'krayt_{checks_mod.check_kind(key).key}',
        )

    def _op_raise(self, daemon, *args):
        return daemon._sandbox_op(*args)

    def _venom_deluge(self, daemon, hunt, engaged, kpos, now) -> None:
        amount = int(round(DELUGE_SHARE * self._reference_hp(engaged, self._last_by_id)))
        self._gear_check(daemon, 'toxin', 'Venom Deluge', kpos, DELUGE_RADIUS_M, amount,
                         "The krayt's throat swells with venom. It will drown anyone without an antitoxin filter.", now)

    def _frightful_presence(self, daemon, hunt, engaged, kpos) -> None:
        if self._gear_checks(daemon):
            self._gear_check(daemon, 'terror', 'Frightful Presence', kpos, FEAR_RADIUS_M, 0,
                             'The krayt draws a vast breath. Its roar will break anyone without a steadfast core.',
                             self._last_now)
            return
        cfg = getattr(daemon, 'config', None)
        dc = int(getattr(cfg, 'krayt_fear_dc', DEFAULT_FEAR_DC) or DEFAULT_FEAR_DC)
        feared = []
        for name, _c, pos in engaged:
            if name in hunt['fear_immune'] or math.dist(pos[:2], kpos[:2]) > FEAR_RADIUS_M:
                continue
            res = self._aoe(daemon, 'circle', pos, 0.6, 0, 360, 0, f'fear:{dc}:{FEAR_SECONDS}')
            if name in (res.get('saved') or ()):
                hunt['fear_immune'].add(name)
            elif name in (res.get('frightened') or ()):
                feared.append(name)
        msg = f'[KRAYT] Frightful Presence! The {KRAYT_NAME} roars across the dunes.'
        seen = 'The krayt roars, and the dunes shake.'
        if feared:
            msg += f" Frightened: {', '.join(feared)}."
            seen += f" {_names(feared)} {'freezes' if len(feared) == 1 else 'freeze'} in fear."
        self._callout(daemon, seen, msg)

    def _layer_breaks(self, daemon, hunt) -> None:
        left, total = hunt['layers_left'], hunt['layers_total']
        rest = {1: 'one layer of hide is left', 2: 'two layers of hide are left', 3: 'three layers of hide are left'}
        self._callout(daemon, f"A plate of the krayt's hide cracks away: {rest.get(left, f'{left} layers of hide are left')}.",
                      f"[KRAYT] A hide layer breaks! {left} of {total} remain.")

    def _bite(self, daemon, hunt, engaged, kobj) -> None:
        target = int(kobj.get('attackTarget') or 0)
        tank = next(((n, c, p) for n, c, p in engaged if self._client_gid(c) == target), None)
        if tank is None:
            return
        name, c, pos = tank
        amount = int(round(BITE_SHARE * self._player_maxhp(c, self._last_by_id)))
        res = self._aoe(daemon, 'circle', pos, 0.8, 0, 360, amount, 'damage+venom:1')
        stacks = (res.get('venom') or {}).get(name)
        if stacks:
            self._callout(daemon, f"The krayt's jaws close on {name}; its venom burns.",
                          f'[KRAYT] Bite! {name} takes {amount} and Krayt Venom x{stacks}.')

    def _tail_sweep(self, daemon, hunt, engaged, kpos, kobj, now) -> None:
        facing = rear_cone_deg(float(kobj.get('facing') or 0.0))
        amount = int(round(TAIL_SHARE * self._reference_hp(engaged, self._last_by_id)))
        self._telegraph(daemon, 'krayt_tail', 'cone', kpos, TAIL_RADIUS_M, facing, TAIL_ARC_DEG, TAIL_WINDUP_MS,
                        amount, f'damage+push:{TAIL_PUSH_M:g}', 'Tail Sweep', now)

    def _saliva(self, daemon, hunt, engaged, kpos, kobj, now) -> None:
        tank_gid = int(kobj.get('attackTarget') or 0)
        others = [(n, c, p) for n, c, p in engaged if self._client_gid(c) != tank_gid]
        if not others:
            return
        name, _c, pos = self.rng.choice(others)
        facing = math.degrees(math.atan2(pos[1] - kpos[1], pos[0] - kpos[0])) % 360.0
        amount = int(round(SALIVA_SHARE * self._reference_hp(engaged, self._last_by_id)))
        self._telegraph(daemon, 'krayt_saliva', 'cone', kpos, SALIVA_RADIUS_M, facing, SALIVA_ARC_DEG, SALIVA_WINDUP_MS,
                        amount, 'damage+venom:3', 'Poisonous Saliva', now)
        self._callout(daemon, f'The krayt rears toward {name}, spitting poisonous saliva. Step aside!',
                      f'[KRAYT] The {KRAYT_NAME} rears toward {name} - Poisonous Saliva! Step aside!')

    def _telegraph(self, daemon, prefix, shape, pos, radius, facing, arc, dur_ms, amount, effect, label, now) -> None:
        if self.telegraphs is None:
            self.telegraphs = flashpoint_mod.RaidTelegraphEngine(daemon)

        def resolved(res, hits, _label=label, _amount=amount):
            if hits:
                what = {'Tail Sweep': 'The tail sweep', 'Poisonous Saliva': 'The saliva'}.get(_label, f'The {_label.lower()}')
                self._callout(daemon, f"{what} catches {_names([str(h) for h in hits])}.",
                              f"[KRAYT] {_label} hits {', '.join(str(h) for h in hits)} for {_amount}.")

        self.telegraphs.spawn(
            self.telegraphs.next_id(prefix), shape, pos, radius, facing_deg=facing, arc_deg=arc, dur_ms=dur_ms,
            color_kind='danger', effect_kind=effect, amount=amount, on_resolve=resolved, label=label, now=now,
        )

    def _spawn_swarm(self, daemon, hunt, kpos, count: int) -> None:
        for idx in range(max(0, min(MAX_SWARM, count))):
            ang = idx * 2.0 * math.pi / max(1, count)
            pos = (kpos[0] + math.cos(ang) * 12.0, kpos[1] + math.sin(ang) * 12.0, kpos[2])
            if hasattr(daemon, '_safe_point'):
                try:
                    pos = daemon._safe_point(pos, clearance=0.8)
                except Exception:
                    pass
            res = None
            if hasattr(daemon, '_spawn_hostile_creature'):
                res = daemon._spawn_hostile_creature(ADD_TEMPLATE, pos, tier='mob', target_level=TARGET_LEVEL, allow_near_hub=True)
            if res:
                hunt['add_ids'].append(int(res[0]))

    def _respawn_at(self, daemon, hunt, pos, layer_hp: int) -> bool:
        old = int(hunt.get('krayt_id') or 0)
        if old > 0:
            self._op(daemon, 'remove_object', old)
        kid = self._spawn_krayt(daemon, pos, layer_hp, min_one=hunt['layers_left'] > 1, frenzy_stacks=hunt['frenzy_stacks'])
        hunt['krayt_id'] = kid
        hunt['missing_steps'] = 0
        return kid > 0

    def _finish_kill(self, daemon, hunt, clients, now) -> None:
        winners = []
        saved_names = []
        by_name = {self._client_name(c): c for c in clients or ()}
        last_by_id = getattr(self, '_last_by_id', {}) or {}
        for pname in sorted(hunt['participants']):
            if admission.held(daemon, pname) or admission.service_blocked(daemon, pname):
                continue
            c = by_name.get(pname)
            if c is None:
                continue
            obj = last_by_id.get(self._client_gid(c)) or {}
            level = int(obj.get('level') or (c.get('guest') or {}).get('level') or 0)
            reward = raids_mod.award_krayt_hunt_rewards(daemon, c, pname, level=level, rng=self.rng)
            if not reward:
                continue
            saved_names.append(pname)
            winners.append(f"{pname}{' (' + reward['catalyst_name'] + ')' if reward.get('catalyst_name') else ''}")
        if saved_names and hasattr(daemon, '_save_players'):
            daemon._save_players(names=saved_names)
        self.hunts_completed += 1
        self._remove(daemon, hunt)
        self.hunt = None
        self._schedule_next(daemon, now)
        names = [w.split(' (')[0] for w in winners]
        self._broadcast(
            daemon,
            f"[KRAYT HUNT] The {KRAYT_NAME} has fallen! Hunters: {', '.join(winners) if winners else 'none present'}.",
            phase='fallen',
            what=(f"hunters brought down the {KRAYT_NAME} in the Dune Sea" + (f": {', '.join(names[:4])}" if names else '')),
        )

    def _escape(self, daemon, hunt, now) -> None:
        self._remove(daemon, hunt)
        self.hunt = None
        self._schedule_next(daemon, now)
        self._broadcast(daemon, f'[KRAYT HUNT] The {KRAYT_NAME} escaped beneath the Dune Sea. No rewards this time.',
                        phase='gone', what=f'the {KRAYT_NAME} escaped back beneath the Dune Sea')

    def step(self, daemon, clients: list[dict], by_id: dict, now: float) -> None:
        if not manages_zone(daemon):
            return
        self._last_by_id = by_id or {}
        if self.hunt is None:
            if self.next_open_at is None:
                self._schedule_next(daemon, now)
            for lead in ALERT_LEADS_SEC:
                if lead not in self.alerts_sent and now >= self.next_open_at - lead:
                    self.alerts_sent.add(lead)
                    if now < self.next_open_at:
                        mins = max(1, int(round((self.next_open_at - now) / 60.0)))
                        self._broadcast(
                            daemon, f'[KRAYT HUNT] Tremors in the Dune Sea: the {KRAYT_NAME} surfaces in ~{mins} min.',
                            phase='stirring',
                            what=f'something enormous is moving deep under the Dune Sea; old hunters say a krayt is waking'
                                 + (f'; {THREAT_WARNING}' if self._gear_checks(daemon) else ''),
                        )
            if now >= self.next_open_at:
                self._open(daemon, now)
            else:
                return

        hunt = self.hunt
        self._last_clients = list(clients or ())
        self._last_now = now
        if self.telegraphs is not None:
            self.telegraphs.tick(now, clients)

        if now >= hunt['window_ends_at']:
            if hunt['stage'] == 'open':
                self.hunt = None
                self._schedule_next(daemon, now)
                self._broadcast(daemon, '[KRAYT HUNT] Nobody answered the hunt. The krayt sleeps on.', phase='gone',
                                what=f'the {KRAYT_NAME} sank back to sleep under the Dune Sea; no hunter went out')
            else:
                self._escape(daemon, hunt, now)
            return

        if hunt['stage'] == 'open':
            if clients:
                if not self._surface(daemon, clients, now):
                    self.hunt = None
                    self._schedule_next(daemon, now)
                    self._broadcast(daemon, '[KRAYT HUNT] The krayt could not surface. The hunt is called off.',
                                    phase='called_off', what=f'the tremors under the Dune Sea have died away')
            return

        kid = int(hunt.get('krayt_id') or 0)
        kobj = (by_id or {}).get(kid)
        if kobj is None:
            hunt['missing_steps'] += 1
            if hunt['missing_steps'] >= 3:
                if hunt['layers_left'] <= 1 and hunt['hp'] <= LAYER_HP * 0.05:
                    self._finish_kill(daemon, hunt, clients, now)
                elif not self._respawn_at(daemon, hunt, hunt['last_pos'] or hunt['anchor'], hunt['hp']):
                    self.stop(daemon, now=now, reason='ended (the krayt was lost)')
            return
        hunt['missing_steps'] = 0
        kpos = tuple(float(v) for v in (kobj.get('pos') or hunt['last_pos'] or hunt['anchor'])[:3])
        hunt['last_pos'] = list(kpos)

        if kobj.get('dead'):
            if hunt['layers_left'] > 1:
                # Something got past min_one_hp (an instant-kill effect): only this layer is lost.
                hunt['layers_left'] -= 1
                hunt['hp'] = LAYER_HP
                if self._respawn_at(daemon, hunt, kpos, LAYER_HP):
                    self._layer_breaks(daemon, hunt)
                else:
                    self.stop(daemon, now=now, reason='ended (the krayt was lost)')
                return
            self._finish_kill(daemon, hunt, clients, now)
            return

        hp = int(kobj.get('hp') if kobj.get('hp') is not None else hunt['hp'])
        if hunt['layers_left'] > 1 and hp <= 1:
            hunt['layers_left'] -= 1
            self._op(daemon, 'sethp', kid, LAYER_HP)
            if hunt['layers_left'] == 1:
                self._op(daemon, 'min_one_hp', kid, 0)
            hp = LAYER_HP
            self._layer_breaks(daemon, hunt)
        hunt['hp'] = hp

        engaged = self._engaged(clients, by_id, kpos, ENGAGE_RADIUS_M)
        for name, _c, _p in engaged:
            hunt['participants'].add(name)
        if self._engaged(clients, by_id, kpos, LEASH_RADIUS_M) or not hunt['pulled']:
            hunt['last_near_at'] = now
        elif now - hunt['last_near_at'] >= LEASH_SEC:
            hunt['hp'] = LAYER_HP
            hunt['pulled'] = False
            if self._respawn_at(daemon, hunt, hunt['anchor'], LAYER_HP):
                hunt['last_near_at'] = now
                self._callout(daemon, 'With no hunters near, the krayt sinks back into the sand; its torn hide mends.',
                              f'[KRAYT] With no hunters near, the {KRAYT_NAME} sinks back to its lair. The current layer mends.')
            else:
                self.stop(daemon, now=now, reason='ended (the krayt was lost)')
            return

        # A late joiner raises the layer count only while the first layer is up.
        if hunt['layers_left'] == hunt['layers_total']:
            want = layers_for(len(engaged))
            if want > hunt['layers_total']:
                hunt['layers_left'] += want - hunt['layers_total']
                hunt['layers_total'] = want
                if hunt['layers_left'] > 1:
                    self._op(daemon, 'min_one_hp', kid, 1)

        if not engaged:
            return
        if not hunt['pulled']:
            hunt['pulled'] = True
            self._frightful_presence(daemon, hunt, engaged, kpos)

        fraction = remaining_fraction(hunt['layers_total'], hunt['layers_left'], hp)
        phase = max(hunt['phase'], phase_for(fraction))
        if phase != hunt['phase']:
            hunt['phase'] = phase
            names = {2: 'Sand Swimmer', 3: 'Death Throes'}
            self._callout(daemon, {2: 'The krayt dives and swims through the sand!',
                                   3: 'The krayt thrashes in its death throes!'}.get(phase, 'The krayt changes its fight!'),
                          f"[KRAYT] Phase {phase}: {names.get(phase, '')}!")
            self._frightful_presence(daemon, hunt, engaged, kpos)
            if phase == 3:
                hunt['next_frenzy_at'] = now + FRENZY_EVERY_SEC
                hunt['next_tail_at'] = min(hunt['next_tail_at'], now + TAIL_EVERY_P3_SEC)
        if phase == 3:
            if now >= hunt['next_frenzy_at']:
                hunt['frenzy_stacks'] += 1
                hunt['next_frenzy_at'] = now + FRENZY_EVERY_SEC
                self._op(daemon, 'tune_npc', kid, '-', '-', 'raid_boss', '-', '-', '-',
                         f"{self._dmg_mult(daemon, hunt['frenzy_stacks']):.3f}")
                self._callout(daemon, "The krayt's frenzy grows; it strikes harder.",
                              f"[KRAYT] Frenzy x{hunt['frenzy_stacks']}: the {KRAYT_NAME} hits harder!")
            if not hunt['swarm_done'] and fraction <= SWARM_AT:
                hunt['swarm_done'] = True
                self._spawn_swarm(daemon, hunt, kpos, len(engaged))
                self._callout(daemon, 'Wraids burst from the sand around the dying krayt!',
                              '[KRAYT] Wraids burst from the sand around the dying krayt!')

        if now >= hunt['next_bite_at']:
            hunt['next_bite_at'] = now + BITE_EVERY_SEC
            self._bite(daemon, hunt, engaged, kobj)
        if now >= hunt['next_tail_at']:
            hunt['next_tail_at'] = now + (TAIL_EVERY_P3_SEC if phase == 3 else TAIL_EVERY_SEC)
            self._tail_sweep(daemon, hunt, engaged, kpos, kobj, now)
        if now >= hunt['next_saliva_at']:
            hunt['next_saliva_at'] = now + self.rng.uniform(*(SALIVA_EVERY_P3_SEC if phase == 3 else SALIVA_EVERY_SEC))
            self._saliva(daemon, hunt, engaged, kpos, kobj, now)
        if self._gear_checks(daemon):
            if not hunt.get('next_deluge_at'):
                hunt['next_deluge_at'] = now + DELUGE_FIRST_SEC
            elif now >= hunt['next_deluge_at']:
                hunt['next_deluge_at'] = now + self.rng.uniform(*(DELUGE_EVERY_P3_SEC if phase == 3 else DELUGE_EVERY_SEC))
                self._venom_deluge(daemon, hunt, engaged, kpos, now)

    # ----- reporting ------------------------------------------------------------------------

    def active_boss_hud(self, by_id: dict | None = None) -> dict | None:
        hunt = self.hunt
        if hunt is None or hunt['stage'] != 'fight' or not hunt.get('krayt_id'):
            return None
        obj = (by_id or {}).get(int(hunt['krayt_id'])) or {}
        hp = int(obj.get('hp') if obj.get('hp') is not None else hunt['hp'])
        layer = int(hunt['layers_total'] - hunt['layers_left'] + 1)
        return dict(
            name=f"{KRAYT_NAME} - hide {layer}/{int(hunt['layers_total'])}",
            wave=int(hunt['phase']),
            total_waves=3,
            hp=max(0, hp),
            max_hp=LAYER_HP,
            ward_active=False,
        )

    def status_summary(self, daemon, now: float | None = None) -> str:
        ts = float(time.monotonic() if now is None else now)
        if getattr(getattr(daemon, 'zone', None), 'zone_id', None) != KRAYT_ZONE_ID:
            return f'[KRAYT HUNT] The krayt hunt takes place in the Dune Sea ({KRAYT_ZONE_ID}).'
        if not manages_zone(daemon):
            return '[KRAYT HUNT] Krayt hunts are paused on this shard (krayt_hunt_interval_sec=0).'
        hunt = self.hunt
        if hunt is None:
            if self.next_open_at is None:
                return '[KRAYT HUNT] The next hunt is being scheduled.'
            mins = max(0, int(round((self.next_open_at - ts) / 60.0)))
            return f'[KRAYT HUNT] The {KRAYT_NAME} sleeps. Next hunt in ~{mins} min.'
        left = max(0, int(round((hunt['window_ends_at'] - ts) / 60.0)))
        if hunt['stage'] == 'open':
            return f'[KRAYT HUNT] The hunt is open: the {KRAYT_NAME} surfaces when a hunter enters the Dune Sea. {left} min left.'
        return (
            f"[KRAYT HUNT] Fighting the {KRAYT_NAME}: hide layer {hunt['layers_total'] - hunt['layers_left'] + 1} "
            f"of {hunt['layers_total']} ({hunt['hp']:,}/{LAYER_HP:,} HP), phase {hunt['phase']}, "
            f"{len(hunt['participants'])} hunters, {left} min left."
        )
