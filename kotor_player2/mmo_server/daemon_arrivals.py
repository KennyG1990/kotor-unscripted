"""New arrivals: class key, epoch, starter kits and first provisioning."""
from __future__ import annotations

import math
import time
from ..mmo_director import ZONE_HUB_SPAWN_OVERRIDES
from ..mmo_progression import effective_level

from . import admission
from .constants import (
    CLASS_ID_TO_KEY,
    DISTRICT_ORDER,
    K2_STARTER_KITS,
    NONFORCE_STARTER_FEATS,
    STARTER_KITS,
)
from .menu_actions import _BoundMenuActions


class ArrivalsMixin:
    """New arrivals: class key, epoch, starter kits and first provisioning."""

    def _guest_class_key(self, guest_entry, prec):
        if prec.get('class_key') in STARTER_KITS:
            return prec['class_key']
        g = (guest_entry or {}).get('guest') or {}
        classes = g.get('classes') or []
        if classes and isinstance(classes[0], dict):
            cid = classes[0].get('clazz') if 'clazz' in classes[0] else classes[0].get('id')
            if cid is not None and int(cid) in CLASS_ID_TO_KEY:
                return CLASS_ID_TO_KEY[int(cid)]
        raw_cls = str(g.get('class') or '').strip().lower()
        if raw_cls in STARTER_KITS:
            return raw_cls
        return 'soldier'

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
        self._save_players(names=[gname])
        if announce and newly:
            self._say(f"[ARRIVAL] {gname} outfitted with {cls_key.title()} starter gear ({newly} items equipped/in bag).")
        return newly

    def _provision_new_guests(self, clients):
        now_prov = time.monotonic()
        self._latest_clients_cache = list(clients or ())
        prev_active = set(self._active_guest_names)
        raw_names = {
            str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
            for c in (clients or ())
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }
        for ename in [
            k for k, exp in self._recently_evicted.items()
            if now_prov >= float(exp) or (k not in raw_names and not admission.held(self, k))
        ]:
            self._recently_evicted.pop(ename, None)
        arriving_names = []
        connected_now = {name for name in prev_active if admission.held(self, name)}
        for idx, c in enumerate(clients or ()):
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            if now_prov < float(self._recently_evicted.get(gname, 0.0)):
                continue
            connected_now.add(gname)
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
                    self._active_client_cids[gname] = cid_int
            tref = str(int(cid)) if cid is not None else gname
            arriving = gname not in self._active_guest_names
            if arriving:
                arriving_names.append(gname)
            # Restore native bytes alongside the profile before the first automatic export.
            prec = self._ensure_player(gname, refresh_from_disk=arriving, include_vault=arriving)
            # Remember the level before title checks and normal active-player saves.
            # Status writers must never be responsible for advancing a profile.
            prec['last_level'] = effective_level(g, prec, self.config.galaxy_mode)
            self._active_guest_names.add(gname)
            pid_saved = int(prec.get('party_id') or 0)
            if pid_saved > 0 and self._party_of(gname) is None:
                p_obj = self.parties.get(pid_saved)
                if p_obj is None:
                    leader_saved = str(prec.get('party_leader') or '').strip() or gname
                    p_obj = dict(id=pid_saved, leader=leader_saved, members=[])
                    self.parties[pid_saved] = p_obj
                    self._next_party_id = max(self._next_party_id, pid_saved + 1)
                if gname not in p_obj['members'] and len(p_obj['members']) < 4:
                    p_obj['members'].append(gname)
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
            if needs_kit:
                cls_key = self._guest_class_key(c, prec)
                self._grant_starter_kit(c, cls_key, announce=True)
                if not prec.get('district') and self.districts:
                    dname = DISTRICT_ORDER[idx % len(DISTRICT_ORDER)]
                    prec['district'] = dname
                    if dname != 'hub_plaza':
                        moved_district = self._move_guest(tref, self.districts[dname])
                self._save_players(names=[gname])
            if (
                arriving
                and not moved_district
                and self.zone.zone_id in ZONE_HUB_SPAWN_OVERRIDES
                and self.districts.get('hub_plaza')
            ):
                gpos = g.get('pos') or c.get('pos')
                near_vanilla = (
                    not isinstance(gpos, (list, tuple))
                    or len(gpos) < 2
                    or (
                        self._vanilla_entry_pos is not None
                        and math.hypot(
                            float(gpos[0]) - self._vanilla_entry_pos[0],
                            float(gpos[1]) - self._vanilla_entry_pos[1],
                        ) <= 12.0
                    )
                )
                if near_vanilla or needs_kit:
                    self._move_guest(tref, self.districts['hub_plaza'])
        for dname in sorted(prev_active - connected_now):
            if now_prov >= float(self._recently_evicted.get(dname, 0.0)):
                self._evict_player(dname, transferring=True)
        self._active_guest_names &= connected_now
        if arriving_names:
            self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=arriving_names)
            self.sync_vault_snapshots(clients=clients)
            self.broadcast_world_clock()
            for aname in arriving_names:
                if admission.held(self, aname):
                    continue
                ag = self._find_guest_by_name(clients, aname)
                if ag is not None:
                    self._materialize_player_quests_for_zone(aname, guest_entry=ag)
                    self._queue_arrival_greeting(aname, now_prov)
                    self._leads_on_arrival(aname, ag, now_prov)
                    self._sync_player_dynamic_journals(aname, guest_entry=ag, notify=False)
                    if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                        self.bounty_mgr.sync_engine_title(self, aname, guest_entry=ag)
                    motd = str(getattr(self.config, 'motd', '') or '').strip()
                    if motd:
                        self._say_private(aname, ag, f"[MOTD] {motd}")
                    ag_cid = ag.get('id')
                    if isinstance(ag_cid, int) and ag_cid > 0 and not self._pending_menus.get(ag_cid):
                        self._maybe_offer_background_once(ag_cid, aname, ag)
