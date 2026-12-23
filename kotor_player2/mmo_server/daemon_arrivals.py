"""New arrivals: class key, epoch, starter kits and first provisioning."""
from __future__ import annotations

import base64
import math
import struct
import time
from .. import destiny as destiny_mod
from .. import origins as origins_mod
from .. import sandbox as sandbox_mod
from ..mmo_director import ZONE_HUB_SPAWN_OVERRIDES
from ..mmo_progression import effective_level

from . import admission, alignment, party_restore, transit, travel_profiles, vaults
from .constants import (
    CLASS_ID_TO_KEY,
    DISTRICT_ORDER,
    K2_STARTER_KITS,
    NONFORCE_STARTER_FEATS,
    STARTER_KITS,
)
from .menu_actions import _BoundMenuActions


def decode_guest_primary_class_id(vault_b64: str) -> int | None:
    """Decode the primary creature class ID from a base64 `net::GuestCharacter` wire payload."""
    s = str(vault_b64 or '').strip()
    if not s:
        return None
    try:
        raw = base64.b64decode(s, validate=True)
    except Exception:
        return None
    if len(raw) < 3 or raw[0] != 23:
        return None
    name_len = struct.unpack_from('<H', raw, 1)[0]
    pos = 3 + name_len + 9  # appearance (i32) + gender (u8) + portrait (i32)
    if len(raw) < pos + 1:
        return None
    class_count = raw[pos]
    pos += 1
    if class_count < 1 or len(raw) < pos + 4:
        return None
    return int(struct.unpack_from('<hh', raw, pos)[0])


def _valid_pos(raw) -> tuple[float, float, float] | None:
    if not isinstance(raw, (list, tuple)) or len(raw) < 2:
        return None
    try:
        x = float(raw[0])
        y = float(raw[1])
        z = float(raw[2]) if len(raw) >= 3 and raw[2] is not None else 0.0
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z)):
        return None
    return (x, y, z)


class ArrivalsMixin:
    """New arrivals: class key, epoch, starter kits and first provisioning."""

    ARRIVAL_MIN_SEPARATION = 1.6
    ARRIVAL_ACCEPT_SEPARATION = 1.35

    def _resolve_reconnect_resume_zone(self, gname: str, prec: dict, raw_target: str) -> tuple[str | None, str]:
        zid = str(raw_target or '').strip().lower()
        if not zid or zid == self.zone.zone_id:
            return (None, '')
        spec = sandbox_mod.ZONE_BY_ID.get(zid)
        if spec is None or spec.kind in ('flashpoint', 'raid'):
            return (None, 'non_resumable')
        mode = sandbox_mod.normalize_galaxy_mode(getattr(self.config, 'galaxy_mode', 'k1'))
        if (mode == 'k1' and spec.game_id == 'k2') or (mode == 'k2' and spec.game_id == 'k1'):
            return (None, 'unavailable')
        if spec.game_id == 'k2':
            target_dir = (
                getattr(self, 'k2_game_dir', None)
                or (self.root if getattr(self.zone, 'game_id', 'k1') == 'k1' else self.game_dir)
            )
        elif spec.game_id == 'k1':
            target_dir = (
                getattr(self, 'k1_game_dir', None)
                or (self.root if getattr(self.zone, 'game_id', 'k1') == 'k2' else self.game_dir)
            )
        else:
            target_dir = self.game_dir
        if not sandbox_mod.zone_installed(self.root if target_dir is None else target_dir, zid):
            return (None, 'unavailable')
        if sandbox_mod.is_ship_zone(zid):
            try:
                if admission.stale_gateway(self, gname):
                    sinfo = self._ship_instance_for(gname, refresh_owner=True, allow_stale_gateway=True)
                else:
                    sinfo = self._ship_instance_for(gname, refresh_owner=True)
            except (travel_profiles.Paused, vaults.OwnerConflict):
                return (None, 'paused')
            if str(sinfo.get('ship_zone_id') or '').lower() != zid:
                return (None, 'ship_access_changed')
        return (zid, 'ok')

    @staticmethod
    def _class_key_from_raw(raw_val) -> str | None:
        if raw_val is None or isinstance(raw_val, bool):
            return None
        if isinstance(raw_val, int):
            return CLASS_ID_TO_KEY.get(raw_val)
        s = str(raw_val).strip()
        if not s:
            return None
        try:
            cid = int(s)
        except ValueError:
            low = s.lower()
            return low if low in STARTER_KITS else None
        return CLASS_ID_TO_KEY.get(cid)

    def _guest_class_key(self, guest_entry, prec, *, allow_vault_export: bool = False):
        if prec.get('class_key') in STARTER_KITS:
            return prec['class_key']
        g = (guest_entry or {}).get('guest') or {}
        classes = g.get('classes') or []
        if classes and isinstance(classes[0], dict):
            for field in ('clazz', 'id', 'class'):
                if field in classes[0]:
                    mapped = self._class_key_from_raw(classes[0].get(field))
                    if mapped is not None:
                        return mapped
        mapped_cls = self._class_key_from_raw(g.get('class'))
        if mapped_cls is not None:
            return mapped_cls
        b64 = str(prec.get('vault_b64') or '').strip()
        if not b64 and allow_vault_export and hasattr(self, '_sandbox_op'):
            gname = str(g.get('name') or (guest_entry or {}).get('name') or '').strip()
            vault_args = (
                ('vault_export', gname)
                if (gname and not any(ch.isspace() for ch in gname))
                else ('vault_export',)
            )
            try:
                res = self._sandbox_op(*vault_args)
                rows = res.get('players') if isinstance(res, dict) else None
                if isinstance(rows, list):
                    match = next(
                        (
                            r for r in rows
                            if isinstance(r, dict)
                            and gname
                            and str(r.get('name') or '').strip().lower() == gname.lower()
                        ),
                        None,
                    )
                    if match is None and len(rows) == 1 and isinstance(rows[0], dict):
                        match = rows[0]
                    if match is not None:
                        b64 = str(match.get('b64') or '').strip()
            except RuntimeError:
                pass
        if b64:
            decoded_cid = decode_guest_primary_class_id(b64)
            if decoded_cid in CLASS_ID_TO_KEY:
                return CLASS_ID_TO_KEY[decoded_cid]
        return 'soldier'

    def _arrival_slot_pos(self, base_pos, occupied, *, slot_hint: int = 0) -> tuple[float, float, float]:
        base = _valid_pos(base_pos)
        if base is None:
            return (0.0, 0.0, 0.0)
        bx, by, bz = base
        others = [p for p in (_valid_pos(o) for o in (occupied or ())) if p is not None]
        if not others:
            return base
        min_here = min(math.hypot(bx - ox, by - oy) for ox, oy, _ in others)
        if min_here >= self.ARRIVAL_MIN_SEPARATION:
            return base
        best_pt = base
        best_clr = min_here
        start_step = int(slot_hint or 0) % 8
        for radius in (1.8, 2.8):
            for k in range(8):
                ang = math.radians(((start_step + k) % 8) * 45.0)
                cand = (bx + radius * math.cos(ang), by + radius * math.sin(ang), bz)
                safe = _valid_pos(self._safe_point(cand, clearance=0.75))
                if safe is None or math.hypot(safe[0] - bx, safe[1] - by) > 4.5:
                    continue
                clr = min(math.hypot(safe[0] - ox, safe[1] - oy) for ox, oy, _ in others)
                if clr >= self.ARRIVAL_ACCEPT_SEPARATION:
                    return safe
                if clr > best_clr:
                    best_clr = clr
                    best_pt = safe
        return best_pt

    def _resolve_walkmesh_entry_point(
        self,
        wp_raw,
        *,
        clearance: float = 0.75,
        max_xy_drift: float = 10.0,
    ) -> tuple[float, float, float] | None:
        """Probe candidate Z elevations so waypoints authored below floor (e.g. manm26ac z=7.5) land on walkmesh."""
        raw = _valid_pos(wp_raw)
        if raw is None:
            return None
        wx, wy, wz = raw
        vanilla = _valid_pos(getattr(self, '_vanilla_entry_pos', None))
        default_z = vanilla[2] if vanilla is not None else wz
        cand_zs: list[float] = []
        for cand_z in (wz, default_z + 1.5, max(wz, default_z) + 60.0, 1024.0):
            if math.isfinite(cand_z) and all(abs(cand_z - prev) >= 0.25 for prev in cand_zs):
                cand_zs.append(float(cand_z))

        saw_explicit_rejection = False
        fallback_pt: tuple[float, float, float] | None = None
        for cand_z in cand_zs:
            try:
                res = self._sandbox_op(
                    'safe_point',
                    f'{wx:.2f}',
                    f'{wy:.2f}',
                    f'{cand_z:.2f}',
                    f'{float(clearance):.2f}',
                )
            except RuntimeError:
                continue
            if not isinstance(res, dict) or not res.get('ok'):
                continue
            pt = (
                _valid_pos((res.get('x'), res.get('y'), res.get('z')))
                if ('x' in res and 'y' in res and 'z' in res)
                else None
            )
            if 'on_walkmesh' in res:
                if (
                    res.get('on_walkmesh') is True
                    and pt is not None
                    and math.hypot(pt[0] - wx, pt[1] - wy) <= max_xy_drift
                ):
                    return pt
                saw_explicit_rejection = True
                continue
            if pt is not None:
                fallback_pt = pt
            break
        if saw_explicit_rejection:
            return None
        if fallback_pt is not None:
            return fallback_pt
        return _valid_pos(self._safe_point(raw, clearance=clearance)) or raw

    def _current_epoch_tag(self) -> str:
        return 'k2' if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else 'k1'

    def _grant_starter_kit(self, guest_entry, cls_key, *, announce=True):
        epoch = self._current_epoch_tag()
        kits = K2_STARTER_KITS if epoch == 'k2' else STARTER_KITS
        cls_key = cls_key if cls_key in kits else 'soldier'
        kit_token = f'{epoch}:{cls_key}'
        g = (guest_entry or {}).get('guest') or {}
        cid = guest_entry.get('id')
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        tref = str(int(cid)) if cid is not None else gname
        prec = self._ensure_player(gname)
        prec['class_key'] = cls_key
        granted_list = list(prec.get('granted_kits') or [])
        granted_items = list(prec.get('granted_items') or [])
        newly = 0
        # Track kits per epoch (`k1:soldier` vs `k2:soldier`) so ferrying K1 -> K2
        # still outfits & auto-equips valid K2 armor/weapons on first arrival.
        has_epoch_kit = (kit_token in granted_list) or (epoch == 'k1' and cls_key in granted_list)
        if not has_epoch_kit:
            missing = [tpl for tpl in kits[cls_key] if tpl not in granted_items or epoch == 'k2']
            if missing:
                try:
                    res = self._sandbox_op('grant', tref, 0, 0, ','.join(missing))
                    added = res.get('items') if isinstance(res.get('items'), list) else None
                    added_set = set(added) if added is not None else set(missing)
                    for tpl in missing:
                        if tpl in added_set or added is None:
                            if tpl not in granted_items:
                                granted_items.append(tpl)
                            newly += 1
                except RuntimeError as err:
                    self.last_give_error = f'{tref} kit: {err}'
            prec['granted_items'] = granted_items
            if kit_token not in granted_list:
                granted_list.append(kit_token)
            if epoch == 'k1' and cls_key not in granted_list:
                granted_list.append(cls_key)
            prec['granted_kits'] = granted_list
            prec['starter_kit_granted'] = True
        feats = NONFORCE_STARTER_FEATS.get(cls_key) or ()
        if feats and not prec.get('awakened') and (not prec.get('starter_feats_granted') or prec.get('feat_class_key') != cls_key):
            try:
                self._sandbox_op('perk', tref, ','.join(str(f) for f in feats), '-', '-')
                prec['starter_feats_granted'] = True
                prec['feat_class_key'] = cls_key
            except RuntimeError:
                pass
        if not prec.get('starter_stipend_granted'):
            start_cr = max(0, int(getattr(self.config, 'starting_credits', 0) or 0))
            if start_cr > 0:
                try:
                    self._sandbox_op('grant', tref, 0, start_cr, '-')
                    prec['credits_granted'] = int(prec.get('credits_granted') or 0) + start_cr
                except RuntimeError as err:
                    self.last_give_error = f'{tref} stipend: {err}'
            max_lvl = 50 if self.config.galaxy_mode in ('k2', 'combined') else 20
            start_lvl = max(1, min(max_lvl, int(getattr(self.config, 'starting_level', 1) or 1)))
            if start_lvl > 1 and self._effective_level(guest_entry) < start_lvl:
                try:
                    self._sandbox_op('set_level', tref, start_lvl)
                except RuntimeError as err:
                    self.last_give_error = f'{tref} starting_level: {err}'
            prec['starter_stipend_granted'] = True
            self._dirty_players.add(gname)
        try:
            self._save_players(names=[gname])
        except (travel_profiles.Paused, vaults.OwnerConflict, RuntimeError):
            self._dirty_players.add(gname)
        if announce and newly:
            self._say(f"[ARRIVAL] {gname} outfitted with {cls_key.title()} starter gear ({newly} items equipped/in bag).")
        return newly

    def _occupied_arrival_positions(
        self,
        guest_positions: dict[str, tuple[float, float, float]],
        exclude_name: str = '',
    ) -> list[tuple[float, float, float]]:
        occupied: list[tuple[float, float, float]] = [
            pos for pname, pos in guest_positions.items() if pname != exclude_name
        ]
        for rec in (getattr(self, 'hub_legends', None) or {}).values():
            if isinstance(rec, dict):
                npos = _valid_pos(rec.get('pos') or rec.get('position'))
                if npos is not None:
                    occupied.append(npos)
        qb = getattr(self, 'quest_broker', None)
        if isinstance(qb, dict):
            qpos = _valid_pos(qb.get('pos') or qb.get('position'))
            if qpos is not None:
                occupied.append(qpos)
        cons = getattr(self, 'zone_consignment_vendor', None)
        if isinstance(cons, dict):
            cpos = _valid_pos(cons.get('pos') or cons.get('position'))
            if cpos is not None:
                occupied.append(cpos)
        for vrec in (getattr(self, 'zone_player_vendors', None) or {}).values():
            if isinstance(vrec, dict):
                vpos = _valid_pos(vrec.get('pos') or vrec.get('position'))
                if vpos is not None:
                    occupied.append(vpos)
        for trec in (getattr(self, 'terminals', None) or {}).values():
            if isinstance(trec, dict):
                tpos = _valid_pos(trec.get('pos') or trec.get('position'))
                if tpos is not None:
                    occupied.append(tpos)
        return occupied

    def _place_arrived_guest(
        self,
        guest_entry: dict,
        gname: str,
        tref: str,
        *,
        idx: int,
        guest_positions: dict[str, tuple[float, float, float]],
        needs_kit: bool = False,
        moved_district: bool = False,
        prec: dict | None = None,
    ) -> None:
        g = (guest_entry or {}).get('guest') or {}
        gpos_vec = _valid_pos(g.get('position') or g.get('pos') or guest_entry.get('pos'))
        if prec is None:
            players = getattr(self, 'players', None)
            prec = players.get(gname) if isinstance(players, dict) else None
        moved_entry = False
        pending_cleared = False
        pending_z = str((prec or {}).get('pending_entry_zone') or '').strip().lower()
        pending_wp = str((prec or {}).get('pending_entry_waypoint') or '').strip().lower()
        if isinstance(prec, dict) and (pending_z or pending_wp):
            prec['pending_entry_zone'] = ''
            prec['pending_entry_waypoint'] = ''
            self._dirty_players.add(gname)
            pending_cleared = True
            if pending_z == self.zone.zone_id and pending_wp:
                wp_raw = (getattr(self, '_entry_waypoints', None) or {}).get(pending_wp)
                if wp_raw is not None:
                    safe_wp = self._resolve_walkmesh_entry_point(wp_raw, clearance=0.75)
                    if safe_wp is not None:
                        occupied = self._occupied_arrival_positions(guest_positions, gname)
                        dest = self._arrival_slot_pos(safe_wp, occupied, slot_hint=idx)
                        moved_entry = self._move_guest(tref, dest)
                        if moved_entry:
                            guest_positions[gname] = dest
        if pending_cleared:
            try:
                self._save_players(names=[gname])
                self._dirty_players.discard(gname)
            except (travel_profiles.Paused, vaults.OwnerConflict, RuntimeError):
                pass
        moved_hub = False
        if (
            not moved_district
            and not moved_entry
            and self.zone.zone_id in ZONE_HUB_SPAWN_OVERRIDES
            and self.districts.get('hub_plaza')
        ):
            near_vanilla = (
                gpos_vec is None
                or (
                    self._vanilla_entry_pos is not None
                    and math.hypot(
                        gpos_vec[0] - self._vanilla_entry_pos[0],
                        gpos_vec[1] - self._vanilla_entry_pos[1],
                    ) <= 12.0
                )
            )
            if near_vanilla or needs_kit:
                occupied = self._occupied_arrival_positions(guest_positions, gname)
                dest = self._arrival_slot_pos(self.districts['hub_plaza'], occupied, slot_hint=idx)
                moved_hub = self._move_guest(tref, dest)
                if moved_hub:
                    guest_positions[gname] = dest
        if not moved_district and not moved_entry and not moved_hub and gpos_vec is not None:
            occupied = self._occupied_arrival_positions(guest_positions, gname)
            if any(
                math.hypot(gpos_vec[0] - ox, gpos_vec[1] - oy) < self.ARRIVAL_ACCEPT_SEPARATION
                for ox, oy, _ in occupied
            ):
                dest = self._arrival_slot_pos(gpos_vec, occupied, slot_hint=idx)
                if dest != gpos_vec and self._move_guest(tref, dest):
                    guest_positions[gname] = dest

    def _skip_vault_sync_names(self, extra=()) -> set[str]:
        out = set(extra or ())
        pending_onb = getattr(self, '_pending_resume_onboarding', None)
        if isinstance(pending_onb, dict):
            out.update(pending_onb.keys())
        deferred_res = getattr(self, '_deferred_resume_players', None)
        if isinstance(deferred_res, set):
            out.update(deferred_res)
        paused_res = getattr(self, '_paused_resume_players', None)
        if isinstance(paused_res, set):
            out.update(paused_res)
        stale_sess = getattr(self, '_stale_gateway_vault_sessions', None)
        if isinstance(stale_sess, dict):
            out.update(stale_sess.keys())
        stale_blk = getattr(self, '_stale_gateway_vault_blocked', None)
        if isinstance(stale_blk, dict):
            out.update(stale_blk.keys())
        return out

    def _detect_stale_gateway_vault(self, gname: str, guest_entry: dict) -> bool:
        if not getattr(self, 'is_gateway', False) or not getattr(self.config, 'authoritative_vault', False):
            return False
        store = getattr(self, 'cluster_store', None)
        if store is None:
            return False
        is_inbound = getattr(self, '_is_inbound_transit', None)
        if callable(is_inbound) and is_inbound(gname):
            return False
        try:
            stored_key, stored_tok, stored_b64 = self._call_store(
                store.load_vault_record_unlocked,
                store.load_vault_record,
                gname,
            )
            if not vaults.valid(stored_key, stored_tok, stored_b64):
                return False
            sessions = vaults.roster([guest_entry])
            captured = vaults.capture(self, sessions, filtered=not any(ch.isspace() for ch in stored_key))
            live = captured.get(gname)
            if not live:
                return False
            live_key, live_tok, live_b64 = live
        except Exception:
            return False
        return (
            live_key == stored_key
            and vaults.token_id(live_tok) == vaults.token_id(stored_tok)
            and live_b64 != stored_b64
        )

    def _hold_stale_gateway_guest(self, gname: str, guest_entry: dict) -> None:
        if gname in self._active_guest_names:
            self._evict_player(gname, transferring=True)
            admission._pop_folded(self._recently_evicted, gname)
            ev_map = getattr(self, '_evicted_sessions', None)
            admission._pop_folded(ev_map, gname)
        stale_blk = getattr(self, '_stale_gateway_vault_blocked', None)
        if isinstance(stale_blk, dict):
            stale_blk[gname] = transit.snapshot(guest_entry)
        self._held_profiles.add(admission.folded(gname))
        self._active_guest_names.discard(gname)
        self._dirty_players.discard(gname)
        self.players.pop(gname, None)
        self._profile_versions.pop(gname, None)
        self._initialized_profiles.pop(gname, None)
        for bag in (
            getattr(self, '_pending_arrival_onboarding', None),
            getattr(self, '_deferred_resume_players', None),
            getattr(self, '_paused_resume_players', None),
        ):
            if isinstance(bag, set):
                bag.discard(gname)
        for mapping in (
            getattr(self, '_pending_resume_onboarding', None),
            getattr(self, '_pending_greetings', None),
        ):
            if isinstance(mapping, dict):
                mapping.pop(gname, None)
        req_sync = getattr(self, '_request_gateway_vault_sync', None)
        if callable(req_sync):
            try:
                req_sync([gname])
            except Exception:
                pass
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else gname
        try:
            self._sandbox_op(
                'say_to',
                tref,
                '[VAULT] Syncing your latest saved character to the gateway - please reconnect once to continue.',
            )
        except RuntimeError:
            pass

    def _provision_new_guests(self, clients):
        now_prov = time.monotonic()
        self._latest_clients_cache = list(clients or ())
        prev_active = set(self._active_guest_names)
        raw_names = {
            str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            for c in (clients or ())
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }
        ev_map = getattr(self, '_evicted_sessions', None)
        raw_folded = {admission.folded(n) for n in raw_names}
        for ename in [
            k for k, exp in self._recently_evicted.items()
            if now_prov >= float(exp) or (admission.folded(k) not in raw_folded and not admission.held(self, k))
        ]:
            self._recently_evicted.pop(ename, None)
            admission._pop_folded(ev_map, ename)
        arriving_names = []
        resume_candidates = []
        resume_notices = []
        fallback_onboarding = []
        deferred_names = set()
        deferred_resolved_names = []
        sync_resume_failed_names = []
        resumed_names = set()
        connected_now = {name for name in prev_active if admission.held(self, name)}
        guest_positions: dict[str, tuple[float, float, float]] = {}
        for c in (clients or ()):
            cg = c.get('guest') or {}
            cgid = cg.get('id')
            cgname = cg.get('name') or c.get('name')
            if not cgid or not cgname:
                continue
            p = _valid_pos(cg.get('position') or cg.get('pos') or c.get('pos'))
            if p is not None:
                guest_positions[cgname] = p
        pending_arr = getattr(self, '_pending_arrival_onboarding', None)
        active_sessions = getattr(self, '_active_client_sessions', None)
        stale_sessions = getattr(self, '_stale_gateway_vault_sessions', None)
        for idx, c in enumerate(clients or ()):
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            ev_key, ev_exp = admission._get_folded(self._recently_evicted, gname)
            if ev_key is not None and now_prov < float(ev_exp or 0.0):
                _, ev_sess = admission._get_folded(ev_map, gname)
                if ev_sess is not None and not transit.same_session(ev_sess, c):
                    admission._pop_folded(self._recently_evicted, gname)
                    admission._pop_folded(ev_map, gname)
                else:
                    if self._detect_stale_gateway_vault(gname, c):
                        if isinstance(stale_sessions, dict):
                            stale_sessions[gname] = transit.snapshot(c)
                        self._clear_pending_menus_for(gname, cid=cid, invoke_dismiss=True)
                        req_sync = getattr(self, '_request_gateway_vault_sync', None)
                        if callable(req_sync):
                            try:
                                req_sync([gname])
                            except Exception:
                                pass
                    continue
            connected_now.add(gname)
            reconnected = False
            prev_sess = active_sessions.get(gname) if isinstance(active_sessions, dict) else None
            if prev_sess is not None and not transit.same_session(prev_sess, c):
                reconnected = True
            if cid is not None:
                try:
                    cid_int = int(cid)
                except (TypeError, ValueError):
                    cid_int = None
                if cid_int is not None:
                    prev_bound = self._pending_menus.get(cid_int)
                    if (
                        isinstance(prev_bound, _BoundMenuActions)
                        and prev_bound.player_name
                        and prev_bound.player_name.lower() != str(gname).lower()
                    ):
                        self._clear_pending_menus_for(cid=cid_int, invoke_dismiss=True)
                    old_cid = self._active_client_cids.get(gname)
                    if old_cid is not None and old_cid != cid_int:
                        self._clear_pending_menus_for(gname, cid=old_cid, invoke_dismiss=True)
                        reconnected = True
                    self._active_client_cids[gname] = cid_int
            if isinstance(active_sessions, dict):
                active_sessions[gname] = transit.snapshot(c)
            if reconnected:
                pending_onb = getattr(self, '_pending_resume_onboarding', None)
                if isinstance(pending_onb, dict):
                    pending_onb.pop(gname, None)
                resume_att = getattr(self, '_resume_attempted', None)
                if isinstance(resume_att, dict):
                    resume_att.pop(gname.lower(), None)
                paused_res = getattr(self, '_paused_resume_players', None)
                if isinstance(paused_res, set):
                    paused_res.discard(gname)
            tref = str(int(cid)) if cid is not None else gname
            arriving = gname not in self._active_guest_names
            if arriving or reconnected:
                arriving_names.append(gname)
                if isinstance(pending_arr, set):
                    pending_arr.add(gname)
                if self._detect_stale_gateway_vault(gname, c):
                    if isinstance(stale_sessions, dict):
                        stale_sessions[gname] = transit.snapshot(c)
                    self._clear_pending_menus_for(gname, cid=cid, invoke_dismiss=True)
                    req_sync = getattr(self, '_request_gateway_vault_sync', None)
                    if callable(req_sync):
                        try:
                            req_sync([gname])
                        except Exception:
                            pass
                elif isinstance(stale_sessions, dict):
                    stale_sessions.pop(gname, None)
            is_stale_gw = admission.stale_gateway(self, gname)
            needs_onboarding = isinstance(pending_arr, set) and gname in pending_arr
            # Restore native bytes alongside the profile before the first automatic export.
            prec = self._ensure_player(gname, refresh_from_disk=arriving, include_vault=arriving)
            # Remember the level before title checks and normal active-player saves.
            # Status writers must never be responsible for advancing a profile.
            if not is_stale_gw:
                prec['last_level'] = effective_level(g, prec, self.config.galaxy_mode)
            self._active_guest_names.add(gname)
            if arriving:
                party_restore.restore(self, gname, prec)
            resuming_here = False
            fallback_here = False
            deferred_resolved_here = False
            paused_set = getattr(self, '_paused_resume_players', None)
            preserve_last_zone = isinstance(paused_set, set) and gname in paused_set
            last_zone_dirty = False
            saved_z = str(prec.get('last_zone') or '').strip().lower()
            same_session_outbound = bool(
                callable(getattr(self, '_has_outbound_transit', None)) and self._has_outbound_transit(c)
            )
            overlapping_outbound = bool(
                callable(getattr(self, '_has_overlapping_transit', None)) and self._has_overlapping_transit(c)
            )
            deferred_set = getattr(self, '_deferred_resume_players', None)
            was_deferred = isinstance(deferred_set, set) and gname in deferred_set
            gateway_can_resume = bool(
                not admission.held(self, gname)
                and getattr(self, 'is_gateway', False)
                and self.transfer_callback is not None
                and not (callable(getattr(self, '_is_inbound_transit', None)) and self._is_inbound_transit(gname))
            )
            if same_session_outbound:
                resuming_here = True
                deferred_names.add(gname)
                if isinstance(deferred_set, set):
                    deferred_set.discard(gname)
                pending_onb = getattr(self, '_pending_resume_onboarding', None)
                if isinstance(pending_onb, dict) and gname not in pending_onb and saved_z and saved_z != self.zone.zone_id:
                    pending_onb[gname] = (cid, saved_z)
            elif overlapping_outbound and saved_z and saved_z != self.zone.zone_id and gateway_can_resume:
                resuming_here = True
                deferred_names.add(gname)
                if isinstance(deferred_set, set):
                    deferred_set.add(gname)
                pending_onb = getattr(self, '_pending_resume_onboarding', None)
                if isinstance(pending_onb, dict):
                    pending_onb.pop(gname, None)
            else:
                if was_deferred:
                    deferred_set.discard(gname)
                    deferred_resolved_here = True
                if not arriving and not reconnected:
                    pending_onb = getattr(self, '_pending_resume_onboarding', None)
                    if isinstance(pending_onb, dict) and gname in pending_onb:
                        _, failed_z = pending_onb.pop(gname)
                        fallback_onboarding.append((gname, failed_z))
                        fallback_here = True
                if (arriving or reconnected or deferred_resolved_here) and gateway_can_resume:
                    if saved_z and saved_z != self.zone.zone_id:
                        resolved_z, reason = self._resolve_reconnect_resume_zone(gname, prec, saved_z)
                        resume_att = getattr(self, '_resume_attempted', None)
                        attempt_key = (cid, resolved_z)
                        if (
                            resolved_z is not None
                            and (not isinstance(resume_att, dict) or resume_att.get(gname.lower()) != attempt_key)
                        ):
                            resume_candidates.append(
                                (gname, cid, resolved_z, sandbox_mod.ZONE_BY_ID[resolved_z], idx)
                            )
                            resuming_here = True
                        elif resolved_z is not None:
                            if deferred_resolved_here:
                                deferred_resolved_names.append(gname)
                        elif reason == 'paused':
                            preserve_last_zone = True
                            if admission.held(self, gname):
                                deferred_names.add(gname)
                                if isinstance(deferred_set, set):
                                    deferred_set.add(gname)
                            else:
                                if isinstance(paused_set, set):
                                    paused_set.add(gname)
                                if deferred_resolved_here:
                                    deferred_resolved_names.append(gname)
                        elif reason in ('ship_access_changed', 'unavailable', 'non_resumable'):
                            if isinstance(paused_set, set):
                                paused_set.discard(gname)
                            if not is_stale_gw:
                                if self.zone.kind not in ('flashpoint', 'raid') and prec.get('last_zone') != self.zone.zone_id:
                                    prec['last_zone'] = self.zone.zone_id
                                    self._dirty_players.add(gname)
                                    last_zone_dirty = True
                                resume_notices.append((gname, reason, saved_z))
                                if deferred_resolved_here:
                                    deferred_resolved_names.append(gname)
                    elif deferred_resolved_here:
                        deferred_resolved_names.append(gname)
                elif deferred_resolved_here:
                    deferred_resolved_names.append(gname)
            if is_stale_gw and not resuming_here:
                self._hold_stale_gateway_guest(gname, c)
                connected_now.discard(gname)
                arriving_names = [n for n in arriving_names if n != gname]
                continue
            if (
                not resuming_here
                and not preserve_last_zone
                and self.zone.kind not in ('flashpoint', 'raid')
                and prec.get('last_zone') != self.zone.zone_id
            ):
                prec['last_zone'] = self.zone.zone_id
                self._dirty_players.add(gname)
                last_zone_dirty = True
            wanted_cls = prec.get('class_key') or self._guest_class_key(c, prec)
            epoch_tag = f'{self._current_epoch_tag()}:{wanted_cls}'
            granted_kits = prec.get('granted_kits') or ()
            needs_kit = (
                (not prec.get('starter_kit_granted'))
                or (
                    wanted_cls in STARTER_KITS
                    and epoch_tag not in granted_kits
                    and not (self._current_epoch_tag() == 'k1' and wanted_cls in granted_kits)
                )
            )
            moved_district = False
            if needs_kit and not resuming_here and not admission.held(self, gname):
                cls_key = self._guest_class_key(c, prec, allow_vault_export=True)
                self._grant_starter_kit(c, cls_key, announce=True)
                has_pending_entry = (
                    str(prec.get('pending_entry_zone') or '').strip().lower() == self.zone.zone_id
                    and bool(str(prec.get('pending_entry_waypoint') or '').strip())
                )
                if not has_pending_entry and not prec.get('district') and self.districts:
                    dname = DISTRICT_ORDER[idx % len(DISTRICT_ORDER)]
                    prec['district'] = dname
                    if dname != 'hub_plaza':
                        occupied = self._occupied_arrival_positions(guest_positions, gname)
                        dest = self._arrival_slot_pos(self.districts[dname], occupied, slot_hint=idx)
                        moved_district = self._move_guest(tref, dest)
                        if moved_district:
                            guest_positions[gname] = dest
                try:
                    self._save_players(names=[gname])
                    if last_zone_dirty:
                        self._dirty_players.discard(gname)
                except (travel_profiles.Paused, vaults.OwnerConflict, RuntimeError):
                    pass
            elif last_zone_dirty:
                try:
                    self._save_players(names=[gname])
                    self._dirty_players.discard(gname)
                except (travel_profiles.Paused, vaults.OwnerConflict, RuntimeError):
                    pass
            if (
                arriving
                or reconnected
                or fallback_here
                or deferred_resolved_here
                or needs_onboarding
            ) and not resuming_here and not admission.held(self, gname):
                self._place_arrived_guest(
                    c,
                    gname,
                    tref,
                    idx=idx,
                    guest_positions=guest_positions,
                    needs_kit=needs_kit,
                    moved_district=moved_district,
                    prec=prec,
                )
        stale_blk_now = getattr(self, '_stale_gateway_vault_blocked', None)
        for dname in sorted(prev_active - connected_now):
            if admission._get_folded(stale_blk_now, dname)[0] is not None:
                continue
            if not admission.recently_evicted(self, dname, now=now_prov):
                self._evict_player(dname, transferring=True)
        self._active_guest_names &= connected_now
        if isinstance(stale_sessions, dict):
            raw_folded = {admission.folded(n) for n in raw_names}
            for sname in list(stale_sessions):
                if (admission.folded(sname) not in raw_folded
                        and admission._get_folded(stale_blk_now, sname)[0] is None):
                    stale_sessions.pop(sname, None)
        arriving_live = [
            n for n in arriving_names
            if not admission.held(self, n) and not admission.service_blocked(self, n)
        ]
        if arriving_live:
            live_clients = [
                c for c in clients
                if not admission.held(self, (c.get('guest') or {}).get('name') or c.get('name'))
                and not admission.service_blocked(self, (c.get('guest') or {}).get('name') or c.get('name'))
            ]
            self._sync_guest_party_and_pvp(live_clients, time.monotonic(), force_names=arriving_live)
            skip_vault = self._skip_vault_sync_names(
                deferred_names | {aname for aname, *_ in resume_candidates}
            )
            if skip_vault:
                self.sync_vault_snapshots(clients=clients, skip_names=skip_vault)
            else:
                self.sync_vault_snapshots(clients=clients)
            self.broadcast_world_clock()
        reconnect_tags = getattr(self, '_reconnect_resume_transfers', None)
        for aname, rcid, rzid, rspec, ridx in resume_candidates:
            if admission.held(self, aname):
                continue
            ag = self._find_guest_by_name(clients, aname)
            if ag is None:
                continue
            if isinstance(getattr(self, '_resume_attempted', None), dict):
                self._resume_attempted[aname.lower()] = (rcid, rzid)
            ok_res = False
            tag = (rcid, aname.lower())
            if isinstance(reconnect_tags, set):
                reconnect_tags.add(tag)
            try:
                ok_res = bool(self.transfer_callback(self, ag, rzid))
            except Exception:
                ok_res = False
            finally:
                if isinstance(reconnect_tags, set):
                    reconnect_tags.discard(tag)
            if ok_res:
                resumed_names.add(aname)
                if isinstance(getattr(self, '_pending_greetings', None), dict):
                    self._pending_greetings.pop(aname, None)
                outbound_now = bool(
                    callable(getattr(self, '_has_outbound_transit', None))
                    and self._has_outbound_transit(ag)
                )
                if outbound_now and isinstance(getattr(self, '_pending_resume_onboarding', None), dict):
                    self._pending_resume_onboarding[aname] = (rcid, rzid)
                elif isinstance(pending_arr, set):
                    pending_arr.discard(aname)
                resume_msg = f"[TRAVEL] Resuming your last location ({rspec.label})..."
                if outbound_now:
                    self._say_private(aname, ag, resume_msg)
                else:
                    tref_res = str(int(rcid)) if rcid is not None else aname
                    try:
                        self._sandbox_op('say_to', tref_res, resume_msg)
                    except RuntimeError:
                        pass
            elif admission.stale_gateway(self, aname):
                self._hold_stale_gateway_guest(aname, ag)
            else:
                sync_resume_failed_names.append(aname)
                if not admission.held(self, aname):
                    fail_needs_kit = False
                    if self.zone.kind not in ('flashpoint', 'raid'):
                        try:
                            rprec = self._ensure_player(aname, mark_dirty=True)
                            rprec['last_zone'] = self.zone.zone_id
                            wanted_cls = rprec.get('class_key') or self._guest_class_key(ag, rprec)
                            epoch_tag = f'{self._current_epoch_tag()}:{wanted_cls}'
                            granted_kits = rprec.get('granted_kits') or ()
                            fail_needs_kit = (
                                (not rprec.get('starter_kit_granted'))
                                or (
                                    wanted_cls in STARTER_KITS
                                    and epoch_tag not in granted_kits
                                    and not (self._current_epoch_tag() == 'k1' and wanted_cls in granted_kits)
                                )
                            )
                            if fail_needs_kit:
                                cls_key = self._guest_class_key(ag, rprec, allow_vault_export=True)
                                self._grant_starter_kit(ag, cls_key, announce=True)
                            self._save_players(names=[aname])
                            self._dirty_players.discard(aname)
                        except (travel_profiles.Paused, vaults.OwnerConflict, RuntimeError):
                            pass
                    self._place_arrived_guest(
                        ag,
                        aname,
                        str(int(rcid)) if rcid is not None else aname,
                        idx=ridx,
                        guest_positions=guest_positions,
                        needs_kit=fail_needs_kit,
                    )
                self._say_private(
                    aname,
                    ag,
                    f"[TRAVEL] Could not resume {rspec.label} right now; arrived at {self.zone.label}.",
                )
        for aname, reason, _saved_z in resume_notices:
            if admission.held(self, aname):
                continue
            ag = self._find_guest_by_name(clients, aname)
            if ag is None:
                continue
            if reason == 'ship_access_changed':
                self._say_private(
                    aname,
                    ag,
                    f"[TRAVEL] Previous starship access changed; docked at {self.zone.label}.",
                )
            else:
                self._say_private(
                    aname,
                    ag,
                    f"[TRAVEL] Previous zone is unavailable on this gateway; arrived at {self.zone.label}.",
                )
        for fname, failed_z in fallback_onboarding:
            if admission.held(self, fname):
                continue
            fg = self._find_guest_by_name(clients, fname)
            if fg is None:
                continue
            fspec = sandbox_mod.ZONE_BY_ID.get(failed_z)
            flabel = fspec.label if fspec else failed_z
            self._say_private(
                fname,
                fg,
                f"[TRAVEL] Could not resume {flabel} right now; arrived at {self.zone.label}.",
            )
        onboarding_names = [
            aname for aname in arriving_names
            if aname not in resumed_names and aname not in deferred_names
        ]
        pending_onb_extra = list(pending_arr) if isinstance(pending_arr, set) else []
        for extra in (
            list(deferred_resolved_names)
            + list(sync_resume_failed_names)
            + [fn for fn, _ in fallback_onboarding]
            + pending_onb_extra
        ):
            if extra not in onboarding_names and extra not in resumed_names and extra not in deferred_names:
                onboarding_names.append(extra)
        for aname in onboarding_names:
            if admission.held(self, aname) or admission.service_blocked(self, aname):
                continue
            ag = self._find_guest_by_name(clients, aname)
            if ag is not None:
                if isinstance(pending_arr, set):
                    pending_arr.discard(aname)
                self._materialize_player_quests_for_zone(aname, guest_entry=ag)
                self._queue_arrival_greeting(aname, now_prov)
                self._leads_on_arrival(aname, ag, now_prov)
                self._sync_player_dynamic_journals(aname, guest_entry=ag, notify=False)
                if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    self.bounty_mgr.sync_engine_title(self, aname, guest_entry=ag)
                arr_prec = self._ensure_player(aname)
                if arr_prec.get('background'):
                    origins_mod.sync_origin_to_engine(self, aname, ag)
                if (arr_prec.get('destiny') or {}).get('id'):
                    destiny_mod.sync_destiny_to_engine(self, aname, ag)
                if bool(getattr(getattr(self, 'config', None), 'alignment_boons', False)):
                    alignment.sync_tier5_boons(self, aname, ag, arr_prec)
                motd = str(getattr(self.config, 'motd', '') or '').strip()
                if motd:
                    self._say_private(aname, ag, f"[MOTD] {motd}")
                ag_cid = ag.get('id')
                if isinstance(ag_cid, int) and ag_cid > 0 and not self._pending_menus.get(ag_cid):
                    self._maybe_offer_background_once(ag_cid, aname, ag)
