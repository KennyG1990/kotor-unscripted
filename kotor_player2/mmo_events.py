"""Timed Galaxy Invasion Alerts, Multi-Wave Defense Events & Shared Reward Chests (`EVENT-1`).

Contracts:
- Single active invasion per shard (`active_event` lock; never stacks overlapping waves).
- Spawns strictly in non-sanctuary frontier sectors >= 25m away from hub_plaza.
- Escalating 2 raider waves -> Event Commander (scaled by `enemy_hp_multiplier`).
- Anti-kill-steal participation tracking unlocks the shared timed victory cache (`PLC_METAL_CASE`, 180s).
- Clean 600s combat timeout and zero-orphan cleanup on expiration or shard shutdown.
"""
from __future__ import annotations

import math
import time

from . import conquest as conquest_mod, dynamic_quests as dq_mod, factions as factions_mod
from .mmo_server import admission, item_receipt, rewards


DEFAULT_EVENT_INTERVAL_SEC = 2700
EVENT_COMBAT_TIMEOUT_SEC = 600.0
EVENT_CHEST_TIMEOUT_SEC = 180.0
EVENT_HUB_CLEARANCE_M = 25.0
EVENT_PARTICIPANT_RADIUS_M = 28.0

PLC_METAL_CASE = dq_mod.PLC_METAL_CASE  # 138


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


def _finite_pt(pt, default_z: float = 0.0) -> tuple[float, float, float] | None:
    """Parse `(x, y[, z])` into a finite 3-float tuple, or return None if invalid."""
    if not isinstance(pt, (list, tuple)) or len(pt) < 2:
        return None
    x = _safe_float(pt[0], math.nan)
    y = _safe_float(pt[1], math.nan)
    z = _safe_float(pt[2] if len(pt) >= 3 else default_z, default_z)
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        return None
    return (x, y, z)


def _has_player_name(bucket, name: str) -> bool:
    """Case-insensitive player membership check without mutating original casing."""
    target = str(name or '').strip().lower()
    if not target or not bucket:
        return False
    return any(str(item or '').strip().lower() == target for item in bucket)

INVASION_PACKS: tuple[dict, ...] = (
    dict(
        id='sith_incursion',
        name='Sith Raider Incursion',
        news='Sith raiders have landed and are attacking anyone nearby',
        raiders='Sith raiders',
        wave1_tpls=('g_sithtroop01', 'g_sithcomm01', 'g_sithtroop01'),
        wave2_tpls=('g_sithcomm01', 'g_darkjedi01', 'g_assaultdroid01', 'g_sithcomm01'),
        commander_name='Invasion Commander Malrik',
        commander_k1='g_darkjedi005',
        commander_k2='g_darkjedi01',
    ),
    dict(
        id='mandalorian_drop',
        name='Mandalorian Drop-Pod Assault',
        news='Mandalorian drop-pods came down and their warriors are attacking anyone nearby',
        raiders='Mandalorians',
        wave1_tpls=('g_mandalor01', 'g_sithtroop01', 'g_assaultdroid01'),
        wave2_tpls=('g_mandalor01', 'g_assaultdroid01', 'g_sithcomm01', 'g_darkjedi01'),
        commander_name='Mandalorian War-Chief Kex',
        commander_k1='g_mandalor01',
        commander_k2='g_sithass01',
    ),
    dict(
        id='rogue_droid_uprising',
        name='Rogue Security Droid Uprising',
        news='security droids have gone rogue and are shooting anyone nearby',
        raiders='rogue droids',
        wave1_tpls=('g_assaultdroid01', 'g_combatdroid01', 'g_assaultdroid01'),
        wave2_tpls=('g_assaultdroid01', 'g_wardroid01', 'g_sithcomm01', 'g_assaultdroid01'),
        commander_name='Prime Siege Automaton',
        commander_k1='g_assaultdroid01',
        commander_k2='g_assaultdroid01',
    ),
)


class GalaxyEventManager:
    """State machine managing timed frontier invasion events and shared victory chests."""

    def __init__(self):
        self.active_event: dict | None = None
        self._last_event_at: float | None = None
        self._event_seq = 0
        self.events_completed = 0

    def is_zone_eligible(self, daemon) -> tuple[bool, str]:
        zone = getattr(daemon, 'zone', None)
        if zone is None:
            return False, 'No active zone loaded.'
        kind = str(getattr(zone, 'kind', '') or '').lower()
        if kind in ('ship', 'flashpoint', 'raid', 'hq', 'sanctuary', 'cantina'):
            return False, f"{zone.label} ({kind}) is a safe sanctuary/instance — invasions spawn in frontier zones only."
        if hasattr(daemon, '_zone_is_safe') and daemon._zone_is_safe():
            return False, f"{zone.label} is a designated Safe Zone — invasions spawn in frontier zones only."
        return True, ''

    def _pick_frontier_anchor(self, daemon) -> tuple[float, float, float]:
        districts = getattr(daemon, 'districts', None) or {}
        hub = _finite_pt(districts.get('hub_plaza'), 0.0) or (0.0, 0.0, 0.0)
        candidates = []
        for key in ('outpost_ridge', 'frontier_camp'):
            fpt = _finite_pt(districts.get(key), hub[2])
            if fpt is not None:
                candidates.append(fpt)
        for camp in (getattr(daemon, 'camps', None) or ()):
            fpt = _finite_pt(camp.get('anchor') if isinstance(camp, dict) else None, 0.0)
            if fpt is not None:
                candidates.append(fpt)
        for pt in (getattr(daemon, 'anchors', None) or ()):
            fpt = _finite_pt(pt, 0.0)
            if fpt is not None:
                candidates.append(fpt)

        # Prefer verified coordinates >= 25m away from hub_plaza
        far_pts = [pt for pt in candidates if math.dist(pt[:2], hub[:2]) >= EVENT_HUB_CLEARANCE_M]
        if far_pts:
            pt = far_pts[0]
        elif candidates:
            # Pick the farthest anchor from hub and offset safely if needed
            pt = max(candidates, key=lambda p: math.dist(p[:2], hub[:2]))
            d = math.dist(pt[:2], hub[:2])
            if d < EVENT_HUB_CLEARANCE_M:
                dx = (pt[0] - hub[0]) if d > 0.1 else 1.0
                dy = (pt[1] - hub[1]) if d > 0.1 else 0.0
                scale = EVENT_HUB_CLEARANCE_M / max(0.1, math.hypot(dx, dy))
                pt = (hub[0] + dx * scale, hub[1] + dy * scale, hub[2])
        else:
            pt = (hub[0] + 30.0, hub[1] + 18.0, hub[2])

        if hasattr(daemon, '_safe_point'):
            try:
                safe = _finite_pt(daemon._safe_point(pt, clearance=1.0), pt[2])
                if safe is not None and math.dist(safe[:2], hub[:2]) >= EVENT_HUB_CLEARANCE_M - 1.0:
                    return safe
            except Exception:
                pass
        return pt

    def _epoch_templates(self, daemon, raw_tpls: tuple[str, ...]) -> tuple[str, ...]:
        is_k2 = (
            getattr(getattr(daemon, 'zone', None), 'game_id', '') == 'k2'
            or getattr(getattr(daemon, 'config', None), 'galaxy_mode', '') == 'k2'
        )
        if not is_k2:
            return raw_tpls
        mapped = []
        for t in raw_tpls:
            tl = str(t).lower()
            if tl in ('g_mandalor01', 'g_combatdroid01', 'g_wardroid01'):
                mapped.append('g_assaultdroid01' if 'droid' in tl else 'g_sithcomm01')
            else:
                mapped.append(tl)
        return tuple(mapped)

    def _spawn_wave(self, daemon, anchor: tuple[float, float, float], tpls: tuple[str, ...], *, tier: str = 'mob') -> list[int]:
        ids: list[int] = []
        cfg = getattr(daemon, 'config', None)
        hp_mult = _safe_float(getattr(cfg, 'enemy_hp_multiplier', 1.0), 1.0, minimum=0.25, maximum=100.0)
        boss_mult = _safe_float(getattr(cfg, 'boss_hp_multiplier', 5.0), 5.0, minimum=1.0, maximum=100.0)
        safe_anchor = _finite_pt(anchor, 0.0) or (0.0, 0.0, 0.0)
        is_k2 = (
            getattr(getattr(daemon, 'zone', None), 'game_id', '') == 'k2'
            or getattr(cfg, 'galaxy_mode', '') == 'k2'
        )
        safe_tpls = self._epoch_templates(daemon, tpls)
        for idx, raw_tpl in enumerate(safe_tpls):
            ang = idx * (2.0 * math.pi / max(1, len(safe_tpls)))
            px = safe_anchor[0] + math.cos(ang) * 2.8
            py = safe_anchor[1] + math.sin(ang) * 2.8
            pz = safe_anchor[2]
            base_hp = 160 if tier == 'mob' else 480
            if tier == 'commander':
                hp_val = max(250, min(30000, int(round(base_hp * hp_mult * max(1.0, boss_mult * 0.45)))))
            else:
                hp_val = max(80, min(30000, int(round(base_hp * hp_mult))))
            res = None
            fallbacks = [raw_tpl, 'g_sithcomm01', 'g_sithtroop01']
            for cand in fallbacks:
                try:
                    res = daemon._sandbox_op('spawn', cand, f'{px:.2f}', f'{py:.2f}', f'{pz:.2f}', 1, hp_val)
                    if res and res.get('id'):
                        break
                except RuntimeError:
                    res = None
            if not res or not res.get('id'):
                continue
            mid = int(res['id'])
            if tier == 'commander':
                try:
                    daemon._sandbox_op('tune_npc', mid, hp_val, 220, 'force_boss', '-', '-', 12 if is_k2 else 9, '-')
                except RuntimeError:
                    pass
            ids.append(mid)
        return ids

    def _despawn_event_objects(self, daemon, ev: dict | None) -> None:
        if not isinstance(ev, dict):
            return
        for mid in list(ev.get('mob_ids') or ()):
            try:
                daemon._sandbox_op('remove_object', int(mid))
            except RuntimeError:
                pass
        ev['mob_ids'] = []
        chid = int(ev.get('chest_id') or 0)
        if chid > 0:
            try:
                daemon._sandbox_op('remove_object', chid)
            except RuntimeError:
                pass
        ev['chest_id'] = 0

    def cleanup(self, daemon) -> bool:
        if self.active_event is None:
            return False
        self._despawn_event_objects(daemon, self.active_event)
        self.active_event = None
        return True

    def start_event(
        self,
        daemon,
        *,
        reason: str = 'scheduled',
        now: float | None = None,
        force_zone: bool = False,
        pack_idx: int | None = None,
    ) -> tuple[bool, str]:
        ts = _safe_float(now, float(time.monotonic())) if now is not None else float(time.monotonic())
        if self.active_event is not None:
            return False, f"Invasion '{self.active_event['name']}' is already active in {daemon.zone.zone_id}."
        if not force_zone:
            ok_z, err_z = self.is_zone_eligible(daemon)
            if not ok_z:
                return False, err_z

        if pack_idx is None:
            pack = INVASION_PACKS[self._event_seq % len(INVASION_PACKS)]
        else:
            pack = INVASION_PACKS[_safe_int(pack_idx, self._event_seq) % len(INVASION_PACKS)]
        self._event_seq += 1
        eid = f"{daemon.zone.zone_id}_{self._event_seq}"
        anchor = self._pick_frontier_anchor(daemon)
        mob_ids = self._spawn_wave(daemon, anchor, pack['wave1_tpls'], tier='mob')
        if not mob_ids:
            return False, f"Failed to spawn invasion wave in {daemon.zone.zone_id}."

        self.active_event = dict(
            event_id=eid,
            name=pack['name'],
            pack=pack,
            zone_id=daemon.zone.zone_id,
            anchor=list(anchor),
            stage='wave1',
            mob_ids=mob_ids,
            chest_id=0,
            chest_expires_at=0.0,
            participants=set(),
            claimed=set(),
            started_at=ts,
            expires_at=ts + EVENT_COMBAT_TIMEOUT_SEC,
            reason=reason,
            news_key=f"{eid}:{int(time.time())}",
        )
        self._last_event_at = ts
        msg = (
            f"[EVENT ALERT] {pack['name']} landed at ({anchor[0]:.0f}, {anchor[1]:.0f}) in {daemon.zone.label}! "
            f"Wave 1 ({len(mob_ids)} raiders) active — defeat the Commander for shared Salvage Cores!"
        )
        self._news(daemon, self.active_event, 'fighting',
                   pack.get('news') or f"raiders have landed and are attacking anyone nearby", msg)
        return True, msg

    @staticmethod
    def _news(daemon, ev: dict, phase: str, what: str, admin_line: str) -> None:
        """An invasion is news where it lands (GUIDE-4): fighting shakes the ground near it, locals talk, a contact
        calls. The raw line is for admins only."""
        if hasattr(daemon, 'world_event'):
            daemon.world_event('galaxy_event', phase=phase, what=what, key=f"invasion:{ev.get('news_key')}",
                               name=str(ev.get('name') or ''), pos=ev.get('anchor'), admin_line=admin_line)
        elif hasattr(daemon, '_log_admin'):
            daemon._log_admin(admin_line)
        elif hasattr(daemon, '_say'):
            daemon._say(admin_line)

    @staticmethod
    def _tell(daemon, pname: str, text: str) -> None:
        if hasattr(daemon, '_say_private'):
            daemon._say_private(pname, None, text)
        elif hasattr(daemon, '_say'):
            daemon._say(text)

    def _record_nearby_participants(self, ev: dict, clients: list[dict], by_id: dict, *, radius: float = EVENT_PARTICIPANT_RADIUS_M) -> None:
        anchor = _finite_pt(ev.get('anchor'), 0.0) or (0.0, 0.0, 0.0)
        live_positions = []
        for mid in (ev.get('mob_ids') or ()):
            mobj = (by_id or {}).get(mid)
            if isinstance(mobj, dict) and not mobj.get('dead'):
                mpt = _finite_pt(mobj.get('pos'), 0.0)
                if mpt is not None:
                    live_positions.append(mpt)
        if not live_positions:
            live_positions.append(anchor)
        for c in (clients or ()):
            g = c.get('guest') or {}
            cname = str(g.get('name') or c.get('name') or '').strip()
            if not cname:
                continue
            pos = _finite_pt(g.get('position'), 0.0)
            if pos is None:
                continue
            if any(math.dist(pos[:2], lp[:2]) <= radius for lp in live_positions):
                if not _has_player_name(ev['participants'], cname):
                    ev['participants'].add(cname)

    def _spawn_victory_chest(self, daemon, ev: dict, now: float) -> None:
        ts = _safe_float(now, float(time.monotonic()))
        anchor = _finite_pt(ev.get('anchor'), 0.0) or (0.0, 0.0, 0.0)
        eid = ev['event_id']
        role = f'event_chest_{eid}'
        chest_id = 0
        try:
            res = daemon._sandbox_op(
                'spawn_placeable',
                PLC_METAL_CASE,
                f'evt_{eid[:18]}',
                role,
                f'{anchor[0]:.2f}',
                f'{anchor[1]:.2f}',
                f'{anchor[2]:.2f}',
                '0.0',
                'Invasion Victory Cache',
            )
            chest_id = int((res or {}).get('id') or 0)
            if chest_id > 0:
                daemon._sandbox_op('interact_register', chest_id, role)
        except RuntimeError:
            chest_id = 0
        ev['stage'] = 'chest'
        ev['chest_id'] = chest_id
        ev['chest_expires_at'] = ts + EVENT_CHEST_TIMEOUT_SEC
        ev['expires_at'] = ev['chest_expires_at']
        self.events_completed += 1

        # Award BOUNTY-1 completion & event unlock immediately to participants
        eligible_participants = [
            pname for pname in list(ev.get('participants') or ())
            if not admission.held(daemon, pname) and not admission.service_blocked(daemon, pname)
        ]
        for pname in eligible_participants:
            prec = daemon._ensure_player(pname, mark_dirty=True)
            prec['events_completed'] = _safe_int(prec.get('events_completed'), 0, minimum=0) + 1
            if hasattr(daemon, 'bounty_mgr') and daemon.bounty_mgr is not None:
                daemon.bounty_mgr.record_progress(daemon, pname, 'contract', 1)
                daemon.bounty_mgr.record_progress(daemon, pname, 'elite', 1)
                daemon.bounty_mgr.evaluate_title_unlocks(prec)
        if eligible_participants:
            daemon._save_players(names=eligible_participants)

        msg = (
            f"[EVENT VICTORY] {ev['pack']['commander_name']} defeated in {daemon.zone.label}! "
            f"Shared Invasion Victory Cache spawned ({int(EVENT_CHEST_TIMEOUT_SEC)}s) — click chest to claim Salvage Cores & Rep!"
        )
        self._news(daemon, ev, 'over', f"{ev['pack']['commander_name']} fell and the {ev['pack'].get('raiders') or 'raiders'} were driven off", msg)
        for pname in sorted(eligible_participants):
            self._tell(daemon, pname, f"{ev['pack']['commander_name']} is down. The raiders left a cache of salvage "
                                      f"where they made their stand.")

    def handle_chest_interact(self, daemon, guest_entry: dict, pname: str, event_id: str, now: float) -> tuple[bool, str]:
        raw_name = (
            ((guest_entry or {}).get('guest') or {}).get('name')
            or (guest_entry or {}).get('name')
            or pname
        )
        if admission.service_blocked(daemon, pname) or admission.service_blocked(daemon, raw_name):
            return False, f"[EVENT] {pname or raw_name}: hyperspace transit in progress - cache unavailable until arrival."
        ev = self.active_event
        pname = rewards.claimant(daemon, guest_entry, pname)
        if not pname:
            return False, 'Cache claim cancelled. Check the active character.'
        ts = _safe_float(now, math.nan)
        if (not ev or ev.get('event_id') != event_id or ev.get('stage') != 'chest' or not ev.get('chest_id')
                or not math.isfinite(ts) or ts >= _safe_float(ev.get('chest_expires_at'), 0)):
            msg = f"[EVENT] {pname}: this invasion reward cache has already expired."
            item_receipt.notify(daemon, guest_entry, pname, msg)
            return False, msg
        if _has_player_name(ev['claimed'], pname):
            msg = f"[EVENT] {pname}: you have already claimed this invasion cache."
            item_receipt.notify(daemon, guest_entry, pname, msg)
            return False, msg
        if ev['participants'] and not _has_player_name(ev['participants'], pname):
            msg = f"[EVENT] {pname}: participation in defending the invasion zone is required to loot this cache."
            item_receipt.notify(daemon, guest_entry, pname, msg)
            return False, msg

        ev['claimed'].add(pname)
        cores = 2 if ev.get('reason') == 'rcon' else 3
        if getattr(daemon, 'craft_mgr', None) is not None:
            daemon.craft_mgr.grant_salvage_core(pname, 'salvage_core_t1', cores)
        award = rewards.grant(daemon, guest_entry, 420, 275, expected=pname)
        prec = daemon._ensure_player(pname, mark_dirty=True)
        pfid = conquest_mod.player_primary_faction(prec)
        rep_note = ''
        if pfid and pfid in factions_mod.FACTION_BY_ID:
            factions_mod.apply_reputation_delta(prec, pfid, 35)
            rep_note = f", +35 {conquest_mod.faction_short_name(pfid)} rep"
            if hasattr(daemon, 'conquest_mgr') and conquest_mod.is_contestable_zone(
                daemon.zone.zone_id, getattr(daemon.config, 'galaxy_mode', 'k1')
            )[0]:
                daemon.conquest_mgr.award_war_kill_pressure(daemon.zone.zone_id, pname, pfid, base_pressure=12.0)
        daemon._save_players(names=[pname])
        msg = f"[EVENT CACHE] {pname} looted +{cores} Salvage Cores, {award.summary}{rep_note}!"
        if hasattr(daemon, '_log_admin'):
            daemon._log_admin(msg)
        if rewards.claimant(daemon, guest_entry, pname):
            item_receipt.notify(daemon, guest_entry, pname, f'Cache claimed. {award.summary}, {cores} salvage cores{rep_note}.')
        return True, msg

    def step(self, daemon, clients: list[dict], by_id: dict, now: float) -> None:
        ts = _safe_float(now, math.nan)
        if not math.isfinite(ts):
            return
        cfg = getattr(daemon, 'config', None)
        interval = _safe_float(
            getattr(cfg, 'event_interval_sec', DEFAULT_EVENT_INTERVAL_SEC),
            float(DEFAULT_EVENT_INTERVAL_SEC),
            minimum=0.0,
        )
        last_at = _safe_float(self._last_event_at, math.nan)
        if not math.isfinite(last_at):
            self._last_event_at = ts
            last_at = ts

        if self.active_event is None:
            if interval > 0 and clients and (ts - last_at) >= interval:
                ok_z, _ = self.is_zone_eligible(daemon)
                if ok_z:
                    self.start_event(daemon, reason='scheduled', now=ts)
                else:
                    self._last_event_at = ts
            return

        ev = self.active_event
        if ev['stage'] in ('wave1', 'wave2', 'commander'):
            if ts >= _safe_float(ev.get('expires_at'), 0.0, minimum=0.0):
                self._despawn_event_objects(daemon, ev)
                self.active_event = None
                self._news(daemon, ev, 'withdrawn', f"the {ev['pack'].get('raiders') or 'raiders'} pulled out before anyone could stop them",
                           f"[EVENT TIMEOUT] {ev['name']} withdrew from {daemon.zone.label} (no orphaned enemies left).")
                return

            self._record_nearby_participants(ev, clients, by_id)
            alive_ids = [
                mid for mid in ev['mob_ids']
                if isinstance((by_id or {}).get(mid), dict) and not by_id[mid].get('dead')
            ]
            ev['mob_ids'] = alive_ids
            if alive_ids:
                return

            anchor = _finite_pt(ev.get('anchor'), 0.0) or (0.0, 0.0, 0.0)
            pack = ev['pack']
            if ev['stage'] == 'wave1':
                w2 = self._spawn_wave(daemon, anchor, pack['wave2_tpls'], tier='mob')
                if w2:
                    ev['stage'] = 'wave2'
                    ev['mob_ids'] = w2
                    self._news(daemon, ev, 'fighting', f"more {pack.get('raiders') or 'raiders'} are coming in, better armed this time",
                               f"[EVENT WAVE 2] {pack['name']} elite reinforcements dropped ({len(w2)} hostiles)!")
                    return
            if ev['stage'] in ('wave1', 'wave2'):
                is_k2 = (
                    getattr(getattr(daemon, 'zone', None), 'game_id', '') == 'k2'
                    or getattr(cfg, 'galaxy_mode', '') == 'k2'
                )
                cmd_tpl = pack['commander_k2'] if is_k2 else pack['commander_k1']
                cmd_ids = self._spawn_wave(daemon, anchor, (cmd_tpl,), tier='commander')
                if cmd_ids:
                    ev['stage'] = 'commander'
                    ev['mob_ids'] = cmd_ids
                    try:
                        daemon._sandbox_op('npc_bark', cmd_ids[0], 11, 2, '4.5', f"{pack['commander_name']} enters the field!")
                    except RuntimeError:
                        pass
                    self._news(daemon, ev, 'fighting', f"{pack['commander_name']} has come to lead the {pack.get('raiders') or 'raiders'}",
                               f"[EVENT COMMANDER] {pack['commander_name']} arrived in {daemon.zone.label}!")
                    return
            self._spawn_victory_chest(daemon, ev, ts)
        elif ev['stage'] == 'chest':
            if ts >= _safe_float(ev.get('chest_expires_at'), 0.0, minimum=0.0):
                self._despawn_event_objects(daemon, ev)
                self.active_event = None
                if hasattr(daemon, '_log_admin'):
                    daemon._log_admin(f"[EVENT ENDED] {ev['name']} victory cache despawned.")

    def status_summary(self, daemon, now: float | None = None) -> str:
        ts = _safe_float(now, float(time.monotonic())) if now is not None else float(time.monotonic())
        ev = self.active_event
        if ev is not None:
            exp = _safe_float(ev.get('expires_at'), ts)
            rem = max(0, int(round(exp - ts)))
            anc = _finite_pt(ev.get('anchor'), 0.0) or (0.0, 0.0, 0.0)
            if ev['stage'] == 'chest':
                return f"[EVENT] {ev['name']} VICTORY CACHE at ({anc[0]:.0f},{anc[1]:.0f}) — {len(ev['claimed'])} claimed, {rem}s left!"
            return (
                f"[EVENT] {ev['name']} ({ev['stage'].upper()}) at ({anc[0]:.0f},{anc[1]:.0f}) — "
                f"{len(ev['mob_ids'])} hostiles left, {len(ev['participants'])} defenders, {rem}s left."
            )
        interval = _safe_float(
            getattr(getattr(daemon, 'config', None), 'event_interval_sec', DEFAULT_EVENT_INTERVAL_SEC),
            float(DEFAULT_EVENT_INTERVAL_SEC),
            minimum=0.0,
        )
        if interval <= 0:
            return "[EVENT] Scheduled Galaxy Invasions are paused on this shard (RCON event_interval_sec=0)."
        last = _safe_float(self._last_event_at, ts)
        wait_rem = max(0, int(round(interval - (ts - last))))
        return f"[EVENT] Sector clear. Next automated Galaxy Invasion alert window in ~{wait_rem}s (RCON: event start)."
