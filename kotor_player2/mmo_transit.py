"""MMO Galaxy Transit, Phased Ebon Hawk, HUD Publishing, and Raid Gates (`V080-3`)."""
import math
import re
import time

from . import (
    mmo_comlink as comlink_mod,
    mmo_economy as econ,
    mmo_raids as raids_mod,
    mmo_ship_fleet as fleet_mod,
    sandbox as sandbox_mod,
)
from .mmo_server import admission, hud_delivery, party_restore, ship_delivery, transit, travel_profiles, vaults
from .mmo_director import PRIMER_SPELL_LABELS
from .mmo_progression import d20_level_from_xp


class TransitAndHudMixin:
    """Galaxy Map transit, per-player Ebon Hawk instances, HUD publishing, and Ops gate checks."""

    def _ebon_hawk_zone_id(self, pname: str | None = None, *, refresh_owner: bool = False):
        if pname:
            return self._active_ship_zone_for(pname, refresh_owner=refresh_owner)
        return sandbox_mod.EBON_HAWK_ZONE_ID

    def _available_ship_hulls(self) -> tuple[sandbox_mod.ShipHullSpec, ...]:
        gmode = str(getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1')
        hulls = sandbox_mod.available_ship_hulls(gmode, root=getattr(self, 'root', None))
        return hulls or (sandbox_mod.SHIP_HULL_BY_KEY['ship_ebon_hawk'],)

    def _player_unlocked_ships(self, prec: dict | str) -> list[str]:
        if isinstance(prec, str):
            prec = self._ensure_player(prec, refresh_from_disk=True)
        raw = [str(k).strip().lower() for k in (prec.get('unlocked_ships') or ()) if str(k).strip()]
        out: list[str] = []
        avail_keys = {h.key for h in self._available_ship_hulls()}
        if 'ship_ebon_hawk' in sandbox_mod.SHIP_HULL_BY_KEY and 'ship_ebon_hawk' in avail_keys:
            out.append('ship_ebon_hawk')
        elif 'ship_ebon_hawk' not in raw:
            raw.insert(0, 'ship_ebon_hawk')
        for k in raw:
            if k in sandbox_mod.SHIP_HULL_BY_KEY and k not in out:
                out.append(k)
        return out or ['ship_ebon_hawk']

    def _active_ship_hull_for(self, owner: str, *, refresh_owner: bool = False) -> sandbox_mod.ShipHullSpec:
        prec = self._ensure_player(owner, refresh_from_disk=refresh_owner)
        return self._ship_hull_for_profile(prec)

    def _ship_hull_for_profile(self, prec):
        unlocked = self._player_unlocked_ships(prec)
        avail = self._available_ship_hulls()
        avail_by_key = {h.key: h for h in avail}
        cur_key = str(prec.get('active_ship_hull') or '').strip().lower()
        if cur_key in unlocked and cur_key in avail_by_key:
            return avail_by_key[cur_key]
        for uk in unlocked:
            if uk in avail_by_key:
                return avail_by_key[uk]
        return avail[0]

    def _active_ship_zone_for(self, pname: str, *, refresh_owner: bool = False) -> str:
        sinfo = self._ship_instance_for(pname, refresh_owner=refresh_owner)
        return str(sinfo.get('ship_zone_id') or sandbox_mod.EBON_HAWK_ZONE_ID)

    def _can_visit_ship(self, visitor: str, owner: str, *, passive=False) -> tuple[bool, str]:
        v_clean = str(visitor or '').strip()
        o_clean = str(owner or '').strip()
        if not v_clean or not o_clean:
            return False, 'missing_owner'
        if v_clean.lower() == o_clean.lower():
            return True, 'owner'
        vp = self._party_of(v_clean)
        op = self._party_of(o_clean)
        if vp and op and vp['id'] == op['id']:
            return True, 'party'
        gmgr = getattr(self, 'guild_mgr', None)
        if gmgr is not None:
            vg = gmgr.guild_of(v_clean)
            og = gmgr.guild_of(o_clean)
            if vg and og and str(vg.get('tag') or '').upper() == str(og.get('tag') or '').upper():
                return True, 'guild'
        if passive:
            # A read-only HUD/phase pass cannot suspend the next guest mid-loop.
            store = getattr(self, 'cluster_store', None)
            oprec = store.load_player(o_clean) if store is not None else None
            if oprec is None:
                oprec = self.players.get(o_clean, {})
        else:
            oprec = travel_profiles.read(self, o_clean)
        invites = {str(x).strip().lower() for x in (oprec.get('ship_guest_invites') or ()) if str(x).strip()}
        if v_clean.lower() in invites:
            return True, 'invite'
        return False, 'not_invited'

    def _effective_hull_unlock_cost(self, pname: str, hull: sandbox_mod.ShipHullSpec) -> tuple[int, str]:
        v_mult = econ._daemon_price_multiplier(self)
        prec = self._ensure_player(pname)
        discounted = False
        reason = 'standard'
        if hull.faction_ids and hull.min_rep > 0:
            rep_map = prec.get('reputation') or {}
            if any(int(rep_map.get(fid, 0)) >= int(hull.min_rep) for fid in hull.faction_ids):
                discounted = True
                reason = f'Faction Rep {hull.min_rep}+'
        if not discounted and hull.crafter_discount:
            cmgr = getattr(self, 'craft_mgr', None)
            if cmgr is not None:
                with cmgr.lock:
                    cmgr._load_unlocked()
                    crec = cmgr._ensure_crafter_unlocked(pname)
                    has_spec = bool(crec.get('specializations'))
                    has_craft = any(
                        str(entry.get('crafter') or '').lower() == str(pname or '').lower()
                        for entry in (cmgr.data.get('crafted_ledger') or {}).values()
                    )
                    if has_spec or has_craft:
                        discounted = True
                        reason = 'Master Crafter Discount'
        base = int(hull.discount_cost if discounted else hull.unlock_cost)
        if base <= 0:
            return 0, 'free'
        scaled = max(min(base, int(hull.unlock_cost)), int(round(base * max(0.25, float(v_mult or 1.0)))))
        return scaled, reason

    @staticmethod
    def _party_ship_owner(party, pname, profile):
        saved = str(profile.get('party_leader') or '').strip()
        if saved and int(profile.get('party_id') or 0) == int(party['id']):
            return saved
        return str(party.get('leader') or pname).strip() or pname

    def _ship_instance_for(self, pname: str, *, refresh_owner: bool = False, allow_stale_gateway: bool = False) -> dict:
        party = self._party_of(pname)
        mode = 'solo'
        if party:
            pid = int(party['id'])
            prec = travel_profiles.read(self, pname, allow_stale_gateway=allow_stale_gateway) if refresh_owner else {}
            owner = self._party_ship_owner(party, pname, prec)
            if refresh_owner and owner != party.get('leader'):
                party['leader'] = owner
            mode = 'party'
        else:
            prec = travel_profiles.read(self, pname, allow_stale_gateway=allow_stale_gateway) if refresh_owner else self._ensure_player(pname)
            saved_pid = party_restore.number(prec)
            visit_owner = str(prec.get('visiting_ship_owner') or '').strip()
            if party_restore.paused(self, prec):
                pid = 0
                owner = pname
            elif saved_pid > 0:
                pid = saved_pid
                owner = str(prec.get('party_leader') or '').strip() or pname
                mode = 'party'
            elif visit_owner and visit_owner.lower() != str(pname or '').strip().lower():
                if refresh_owner:
                    allowed_v, _ = self._can_visit_ship(pname, visit_owner)
                else:
                    allowed_v, _ = self._can_visit_ship(pname, visit_owner, passive=True)
                if allowed_v:
                    owner_party = self._party_of(visit_owner)
                    pid = int(owner_party['id']) if owner_party else 0
                    owner = str(owner_party['leader']) if owner_party else visit_owner
                    mode = 'visitor'
                else:
                    prec['visiting_ship_owner'] = ''
                    self._dirty_players.add(pname)
                    pid = 0
                    owner = pname
            else:
                pid = 0
                owner = pname
        is_captain = (mode == 'solo') or (mode == 'party' and owner.lower() == str(pname or '').strip().lower())
        phase_id = sandbox_mod.ebon_hawk_phase_id(party_id=pid, player_name=owner)
        if refresh_owner:
            owner_prec = travel_profiles.read(self, owner) if owner != pname else prec
        elif admission.held(self, owner):
            # Keep passive phase/HUD reads on the existing party, without resuming a held captain.
            owner_prec = self.players.get(owner, {})
        else:
            owner_prec = self._ensure_player(owner)
        hull = self._ship_hull_for_profile(owner_prec)
        ship_planet = str(owner_prec.get('ship_planet') or '').strip().lower()
        if ship_planet == 'manm26aa':
            ship_planet = 'manm26ad'
        elif ship_planet == 'tat_m17aa':
            ship_planet = 'tat_m17ab'
        sp_spec = sandbox_mod.ZONE_BY_ID.get(ship_planet)
        if sp_spec is None or (
            ship_planet not in sandbox_mod.PLANET_SPACEPORT.values()
            and sp_spec.kind not in ('flashpoint', 'raid')
        ):
            ship_planet = sandbox_mod.DEFAULT_HUB_ZONE_ID
        return dict(
            mode=mode,
            owner=owner,
            party_id=pid,
            phase_id=int(phase_id),
            is_captain=is_captain,
            ship_planet=ship_planet,
            hull_key=hull.key,
            hull_name=hull.name,
            hull_short=hull.short_name,
            ship_zone_id=hull.zone_id,
        )

    def _unlock_ship_hull(self, speaker: str, guest_entry: dict | None, query: str) -> tuple[bool, str]:
        if admission.service_blocked(self, speaker):
            return False, f"[SHIP] {speaker}: hyperspace transit in progress - hangar unavailable until arrival."
        hull = sandbox_mod.resolve_ship_hull(query)
        if hull is None:
            opts = ', '.join(h.short_name for h in self._available_ship_hulls())
            msg = f"[SHIP] {speaker}: unknown starship hull '{query}'. Available: {opts}."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        avail_keys = {h.key for h in self._available_ship_hulls()}
        if hull.key not in avail_keys:
            msg = f"[SHIP] {speaker}: {hull.name} requires {hull.game_id.upper()} content / Combined mode."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        prec = self._ensure_player(speaker, refresh_from_disk=True)
        unlocked = self._player_unlocked_ships(prec)
        if hull.key in unlocked:
            msg = f"[SHIP] {speaker}: {hull.name} is already unlocked! Select it in the hangar."
            self._say_to_player(speaker, guest_entry, msg)
            return True, msg
        cost, disc_note = self._effective_hull_unlock_cost(speaker, hull)
        tref = econ._target_ref(guest_entry, speaker)
        if cost > 0 and guest_entry is not None:
            try:
                credits, _ = econ.inspect_inventory(self, guest_entry, speaker)
            except RuntimeError as err:
                msg = f"[SHIP] {speaker}: cannot verify wallet ({err})."
                self._say_to_player(speaker, guest_entry, msg)
                return False, msg
            if credits < cost:
                msg = f"[SHIP] {speaker}: need {cost} cr ({disc_note}) to commission {hull.name} (have {credits} cr)."
                self._say_to_player(speaker, guest_entry, msg)
                return False, msg
            try:
                self._sandbox_op('grant', tref, 0, -cost, '-')
            except RuntimeError as err:
                msg = f"[SHIP] {speaker}: credit debit failed ({err})."
                self._say_to_player(speaker, guest_entry, msg)
                return False, msg
        unlocked.append(hull.key)
        prec['unlocked_ships'] = unlocked
        self._dirty_players.add(speaker)
        try:
            self._save_players(names=[speaker])
        except Exception as err:
            if cost > 0 and guest_entry is not None:
                try:
                    self._sandbox_op('grant', tref, 0, cost, '-')
                except RuntimeError:
                    pass
            msg = f"[SHIP] {speaker}: failed saving unlock ({err})."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        msg = f"[SHIP UNLOCKED] {speaker} commissioned {hull.name} (-{cost} cr, {disc_note})! Select it in the hangar."
        self._say_to_player(speaker, guest_entry, msg)
        return True, msg

    def _select_ship_hull(self, speaker: str, guest_entry: dict | None, query: str) -> tuple[bool, str]:
        if admission.service_blocked(self, speaker):
            return False, f"[SHIP] {speaker}: hyperspace transit in progress - hangar unavailable until arrival."
        hull = sandbox_mod.resolve_ship_hull(query)
        if hull is None:
            opts = ', '.join(h.short_name for h in self._available_ship_hulls())
            msg = f"[SHIP] {speaker}: unknown starship hull '{query}'. Available: {opts}."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        avail_keys = {h.key for h in self._available_ship_hulls()}
        if hull.key not in avail_keys:
            msg = f"[SHIP] {speaker}: {hull.name} is unavailable on this server epoch."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        prec = self._ensure_player(speaker, refresh_from_disk=True)
        unlocked = self._player_unlocked_ships(prec)
        if hull.key not in unlocked:
            cost, disc_note = self._effective_hull_unlock_cost(speaker, hull)
            msg = (
                f"[SHIP LOCKED] {speaker}: {hull.name} is not unlocked "
                f"(commission it in the hangar for {cost} cr [{disc_note}])."
            )
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        prec['active_ship_hull'] = hull.key
        prec['visiting_ship_owner'] = ''
        self._dirty_players.add(speaker)
        self._save_players(names=[speaker])
        msg = f"[FLAGSHIP] {speaker} set active flagship to {hull.name} ({hull.zone_id})."
        self._say_to_player(speaker, guest_entry, msg)
        return True, msg

    def _invite_to_ship(self, speaker: str, guest_entry: dict | None, target_query: str, clients) -> tuple[bool, str]:
        if admission.service_blocked(self, speaker):
            return False, f"[SHIP] {speaker}: hyperspace transit in progress - boarding access unavailable until arrival."
        raw = str(target_query or '').strip()
        if not raw:
            msg = f"[SHIP] {speaker}: name a player to clear for boarding."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        target = self._find_guest_by_name(clients or (), raw)
        tname = ((target.get('guest') or {}).get('name') or target.get('name') or raw) if target else raw
        if tname.lower() == speaker.lower():
            msg = f"[SHIP] {speaker}: you already command your own flagship."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        prec = self._ensure_player(speaker, refresh_from_disk=True)
        invites = [str(x).strip() for x in (prec.get('ship_guest_invites') or ()) if str(x).strip()]
        if tname.lower() not in {x.lower() for x in invites}:
            invites.append(tname)
        prec['ship_guest_invites'] = invites[-16:]
        self._dirty_players.add(speaker)
        self._save_players(names=[speaker])
        msg = f"[SHIP INVITE] {speaker} granted boarding clearance to {tname}."
        self._say(msg)
        return True, msg

    def _kick_from_ship(self, speaker: str, guest_entry: dict | None, target_query: str, clients) -> tuple[bool, str]:
        if admission.service_blocked(self, speaker):
            return False, f"[SHIP] {speaker}: hyperspace transit in progress - boarding access unavailable until arrival."
        raw = str(target_query or '').strip()
        if not raw:
            msg = f"[SHIP] {speaker}: name a player to remove."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg
        target_c = self._find_guest_by_name(clients or (), raw)
        tname = ((target_c.get('guest') or {}).get('name') or target_c.get('name') or raw) if target_c else raw
        if tname.lower() == speaker.lower():
            msg = f"[SHIP] {speaker}: cannot kick yourself from your own hull."
            self._say_to_player(speaker, guest_entry, msg)
            return False, msg

        try:
            prec = self._ensure_player(speaker, refresh_from_disk=True)
            tprec = self._ensure_player(tname, refresh_from_disk=True)
        except (travel_profiles.Paused, vaults.OwnerConflict):
            return False, '[SHIP] Boarding access unchanged. Character progress needs review.'
        invites = [str(x).strip() for x in (prec.get('ship_guest_invites') or ()) if str(x).strip()]
        revoke_keys = {raw.lower(), tname.lower()}
        kept = [x for x in invites if x.lower() not in revoke_keys]
        prec['ship_guest_invites'] = kept
        self._dirty_players.add(speaker)

        was_visiting = str(tprec.get('visiting_ship_owner') or '').lower() == speaker.lower()
        if was_visiting:
            tprec['visiting_ship_owner'] = ''
            self._dirty_players.add(tname)
        self._save_players()
        if target_c is not None and sandbox_mod.is_ship_zone(self.zone.zone_id):
            my_phase = int(self._ship_instance_for(speaker, refresh_owner=True)['phase_id'])
            t_cur = self._ship_instance_for(tname, refresh_owner=True)
            if was_visiting or int(t_cur['phase_id']) == my_phase:
                self._eject_guest_from_ship(tname, target_c, fallback_planet=t_cur['ship_planet'])
        msg = f"[SHIP] {speaker} revoked boarding clearance for {tname}."
        self._say(msg)
        return True, msg

    def _eject_guest_from_ship(self, target_name: str, guest_entry: dict | None, *, fallback_planet: str = sandbox_mod.DEFAULT_HUB_ZONE_ID) -> None:
        dest_z = str(fallback_planet or sandbox_mod.DEFAULT_HUB_ZONE_ID).strip().lower()
        if dest_z not in sandbox_mod.PLANET_SPACEPORT.values():
            dest_z = sandbox_mod.DEFAULT_HUB_ZONE_ID
        if self.transfer_callback is not None and guest_entry is not None:
            self._travel_to_zone(target_name, dest_z, guest_entry=guest_entry)
            return
        ship_delivery.publish(self, target_name, guest_entry, 0, force=True)

    def _enforce_ship_access_on_membership_change(self, target_name: str, guest_entry: dict | None, clients) -> None:
        tprec = self._ensure_player(target_name, refresh_from_disk=True)
        v_owner = str(tprec.get('visiting_ship_owner') or '').strip()
        if v_owner and not self._can_visit_ship(target_name, v_owner)[0]:
            tprec['visiting_ship_owner'] = ''
            self._dirty_players.add(target_name)
            self._save_players(names=[target_name])
        if not sandbox_mod.is_ship_zone(self.zone.zone_id):
            return
        sinfo = self._ship_instance_for(target_name, refresh_owner=True)
        # If player is currently inside a ship zone other than their active own ship (e.g. left party on Corvette), eject to spaceport
        cur_hull = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(self.zone.zone_id)
        if sinfo['owner'].lower() == str(target_name or '').strip().lower() and cur_hull is not None:
            own_unlocked = self._player_unlocked_ships(tprec)
            if cur_hull.key not in own_unlocked or self.zone.zone_id != sinfo['ship_zone_id']:
                live_g = guest_entry or self._find_guest_by_name(clients or (), target_name)
                self._eject_guest_from_ship(target_name, live_g, fallback_planet=sinfo['ship_planet'])
                return
        row = guest_entry or self._find_guest_by_name(clients or (), target_name)
        ship_delivery.publish(self, target_name, row, int(sinfo['phase_id']), force=True)

    def _may_prepare_travel(self, speaker, entry):
        check = getattr(self, 'travel_preflight', None)
        if check is None or self.transfer_callback is None:
            return True
        return bool(entry and transit.identity(entry)[0] == speaker and check(self, entry))

    def _may_prepare_ramp(self, speaker, entry, clients):
        if not self._may_prepare_travel(speaker, entry):
            return False
        party = self._party_of(speaker)
        if not party:
            return True
        for member in party.get('members', ()):
            guest = self._find_guest_by_name(clients, member)
            if guest and not self._may_prepare_travel(member, guest):
                # Read the same leader as the ramp without replacing a dirty profile.
                # A non-captain may still disembark alone.
                profile = travel_profiles.read(self, speaker)
                owner = self._party_ship_owner(party, speaker, profile)
                return owner.lower() != speaker.strip().lower()
        return True

    @travel_profiles.guarded
    def _board_ship(self, speaker: str, guest_entry: dict | None, target_arg: str = '', clients=None) -> bool:
        if not self._may_prepare_travel(speaker, guest_entry):
            return False
        if self.transfer_callback is not None and guest_entry is not None:
            try:
                if (guest_entry.get('guest') or {}).get('name') != speaker or not transit.connected(self, guest_entry):
                    return False
            except (RuntimeError, OSError, AttributeError):
                return False
        arg = str(target_arg or '').strip()
        cur_z = str(getattr(getattr(self, 'zone', None), 'zone_id', '') or '').strip().lower()
        if not arg:
            prec = travel_profiles.read(self, speaker)
            if prec.get('visiting_ship_owner'):
                prec['visiting_ship_owner'] = ''
                self._dirty_players.add(speaker)
                travel_profiles.save(self, [speaker])
            sinfo = self._ship_instance_for(speaker, refresh_owner=True)
            hull = sandbox_mod.SHIP_HULL_BY_KEY.get(sinfo['hull_key'], sandbox_mod.SHIP_HULL_BY_KEY['ship_ebon_hawk'])
            owner_prec = self._ensure_player(sinfo['owner'])
            ok_stage, stage_msg = fleet_mod.can_spaceport_board_hull(self, owner_prec, hull, cur_z)
            if not ok_stage:
                self._say_to_player(speaker, guest_entry, stage_msg)
                return False
            return self._travel_to_zone(speaker, hull.zone_id, guest_entry=guest_entry)

        hull = sandbox_mod.resolve_ship_hull(arg)
        if hull is not None:
            prec = travel_profiles.read(self, speaker)
            if hull.key not in self._player_unlocked_ships(prec):
                cost, disc_note = self._effective_hull_unlock_cost(speaker, hull)
                self._say_to_player(
                    speaker, guest_entry,
                    f"[SHIP LOCKED] {speaker}: unlock {hull.name} in the hangar first ({cost} cr [{disc_note}]).",
                )
                return False
            ok_stage, stage_msg = fleet_mod.can_spaceport_board_hull(self, prec, hull, cur_z)
            if not ok_stage:
                self._say_to_player(speaker, guest_entry, stage_msg)
                return False
            prec['active_ship_hull'] = hull.key
            prec['visiting_ship_owner'] = ''
            orbit = fleet_mod.staged_orbit_for(prec, hull.key)
            if orbit:
                prec['ship_planet'] = orbit
            self._dirty_players.add(speaker)
            travel_profiles.save(self, [speaker])
            return self._travel_to_zone(speaker, hull.zone_id, guest_entry=guest_entry)

        # Otherwise treat target_arg as another player's name to board their flagship
        target_c = self._find_guest_by_name(clients or (), arg)
        owner_name = ((target_c.get('guest') or {}).get('name') or target_c.get('name') or arg) if target_c else arg
        allowed, _ = self._can_visit_ship(speaker, owner_name)
        if not allowed:
            self._say_to_player(
                speaker, guest_entry,
                f"[SHIP ACCESS DENIED] {speaker}: you do not have party, guild, or invited clearance for {owner_name}'s ship.",
            )
            return False
        owner_prec = travel_profiles.read(self, owner_name)
        dest_hull = self._active_ship_hull_for(owner_name)
        ok_stage, stage_msg = fleet_mod.can_spaceport_board_hull(self, owner_prec, dest_hull, cur_z)
        if not ok_stage:
            self._say_to_player(speaker, guest_entry, stage_msg)
            return False
        prec = travel_profiles.read(self, speaker)
        prec['visiting_ship_owner'] = owner_name
        self._dirty_players.add(speaker)
        travel_profiles.save(self, [speaker])
        return self._travel_to_zone(speaker, dest_hull.zone_id, guest_entry=guest_entry)

    def _unstuck_to_hub(self, speaker: str, guest_entry: dict) -> bool:
        if admission.service_blocked(self, speaker):
            return False
        dpt = self._safe_point(self.districts.get('hub_plaza') or (0.0, 0.0, 0.0), clearance=0.75)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else speaker
        self._move_guest(tref, dpt)
        prec = self._ensure_player(speaker, mark_dirty=True)
        prec['district'] = 'hub_plaza'
        self._dirty_players.add(speaker)
        self._save_players()
        self._say(f"[UNSTUCK] {speaker} returned cleanly to hub_plaza.")
        return True

    def expect_player_phase(self, player_name: str, phase_id: int) -> bool:
        ship_delivery.invalidate_connection(self, str(player_name))
        try:
            reply = self._sandbox_op('phase', 'expect', str(player_name), int(phase_id))
            return (reply.get('ok') is True and reply.get('player') == player_name
                    and reply.get('phase_id') == phase_id)
        except RuntimeError:
            return False

    def _move_guest(self, who_or_gid, pos):
        if not who_or_gid or not pos:
            return False
        try:
            res = self._sandbox_op(
                'move', str(who_or_gid),
                f'{float(pos[0]):.2f}', f'{float(pos[1]):.2f}', f'{float(pos[2]):.2f}',
            )
            return bool(res.get('ok', True))
        except RuntimeError:
            return False

    def _transfer_player_or_party(self, speaker, guest_entry, target_zone, clients):
        """Transfer `speaker` — or their entire local custom party — to `target_zone`."""
        party = self._party_of(speaker)
        if party and self.transfer_callback is not None and clients:
            to_move = []
            for mname in list(party.get('members') or ()):
                ge = self._find_guest_by_name(clients, mname)
                if ge is not None:
                    to_move.append((mname, ge))
            if to_move:
                moved = False
                for mname, ge in to_move:
                    if self._travel_to_zone(mname, target_zone, guest_entry=ge):
                        moved = True
                return moved
        return self._travel_to_zone(speaker, target_zone, guest_entry=guest_entry)

    @travel_profiles.guarded
    def _disembark_ebon_hawk_crew(self, speaker, guest_entry, dest_id: str | None, clients):
        """Disembark from any phased starship: Party Leader moves all aboard party members together; others move solo."""
        try:
            live_clients = self.host.state('netstatus').get('clients') or ()
        except (RuntimeError, OSError, AttributeError):
            return False
        if (not guest_entry or not self._may_prepare_ramp(speaker, guest_entry, live_clients)
                or (guest_entry.get('guest') or {}).get('name') != speaker
                or not transit.matches_roster(guest_entry, live_clients)):
            return False
        sinfo = self._ship_instance_for(speaker, refresh_owner=True)
        if dest_id is None:
            dest_id = sinfo['ship_planet']
        dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
        dest_lbl = dest_spec.label if dest_spec else dest_id
        ship_lbl = sinfo.get('hull_name') or 'Ebon Hawk'
        if sinfo['mode'] == 'party' and sinfo['is_captain'] and self.transfer_callback is not None and live_clients:
            party = self._party_of(speaker)
            members = list(party.get('members') or ()) if party else [speaker]
            to_move = []
            for mname in members:
                ge = self._find_guest_by_name(live_clients, mname)
                if ge is not None:
                    to_move.append((mname, ge))
            if to_move:
                if any(not self._may_prepare_travel(m, entry) for m, entry in to_move):
                    return False
                crew_names = [m for m, _ in to_move]
                for member in crew_names:
                    travel_profiles.read(self, member)
                if dest_id in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(dest_id, speaker, guest_entry, crew_names):
                    return False
                if self._raid_attunement_block(dest_id, speaker, guest_entry, crew_names):
                    return False
                self._say_to_ship(
                    speaker,
                    f"[{ship_lbl.upper()}] {speaker}'s crew ({len(to_move)}) disembarking together at {dest_lbl}!",
                )
                moved = False
                for mname, ge in to_move:
                    if self._travel_to_zone(mname, dest_id, guest_entry=ge):
                        moved = True
                return moved
        return self._travel_to_zone(speaker, dest_id, guest_entry=guest_entry)

    def _publish_mmo_hud(self, clients, by_id, now, *, roster=None):
        if not clients:
            return
        hud_sanctuary = self._zone_is_safe()
        # Objective header + detail (<= 38 ASCII chars so bitmap font stays inside 290*scale card)
        if self.flashpoint is not None:
            ot, od = self.flashpoint.current_objective()
        elif sandbox_mod.is_ship_zone(self.zone.zone_id):
            hull_spec = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(self.zone.zone_id)
            ot = f"{hull_spec.short_name if hull_spec else 'Ebon Hawk'} - Ship Interior"
            od = 'Plot Galaxy Map, exit via Ramp!'
        elif self.relic_rift and self.relic_rift.get('active'):
            carrier = self.relic_rift.get('carrier')
            if carrier:
                eta = max(0, int(round(float(self.relic_rift.get('capture_at') or 0.0) - now)))
                ot = 'HOLOCRON RIFT CONTESTED'
                od = f'Carrier: {str(carrier)[:12]} ({eta}s left)'
            else:
                ot = 'ANCIENT HOLOCRON RIFT'
                od = 'Clear Sentinels & click Holocron!'
        else:
            ot = self.zone.label[:32]
            if hud_sanctuary:
                od = (
                    'Safe hub: use the terminals'
                    if self.zone.is_hub
                    else 'Safe city sector - PvP disabled'
                )
            else:
                od = 'HOSTILE ZONE - PvP & Bosses active!'

        boss_active = False
        boss_name = ''
        boss_phase = 1
        boss_max_phase = 4
        boss_hp = 0
        boss_max_hp = 1
        boss_ward = False
        if self.boss and self.boss.get('id') is not None:
            bid = int(self.boss['id'])
            bobj = by_id.get(bid)
            if bobj and not bobj.get('dead'):
                bx = float(bobj.get('x', self.boss['anchor'][0]))
                by = float(bobj.get('y', self.boss['anchor'][1]))
                near_player = False
                for c in clients:
                    pos = ((c.get('guest') or {}).get('position') or [])
                    if len(pos) >= 2 and math.hypot(float(pos[0]) - bx, float(pos[1]) - by) <= 48.0:
                        near_player = True
                        break
                if self.zone.kind == 'flashpoint' or bool(self.boss.get('engaged')) or near_player:
                    boss_active = True
                    base_bname = str(self.boss.get('name') or 'World Boss')
                    btgt = int(bobj.get('attackTarget') or bobj.get('target') or 0)
                    tgt_name = ''
                    if btgt > 0:
                        for c in clients:
                            cg = c.get('guest') or {}
                            if int(cg.get('id') or 0) == btgt:
                                tgt_name = str(cg.get('name') or c.get('name') or '').strip()
                                break
                    boss_name = f"{base_bname[:28]} -> {tgt_name[:24]}"[:64] if tgt_name else base_bname[:64]
                    boss_phase, boss_max_phase = self._boss_human_phase()
                    boss_hp = max(0, int(bobj.get('hp') or 0))
                    boss_max_hp = max(1, int(bobj.get('maxhp') or self.boss.get('maxhp') or 1))
                    boss_ward = bool(self.boss.get('ward_active'))
        if not boss_active and getattr(self, 'krayt_mgr', None) is not None:
            k_hud = self.krayt_mgr.active_boss_hud(by_id)
            if k_hud is not None:
                boss_active = True
                boss_name = str(k_hud['name'])[:64]
                boss_phase = int(k_hud['wave'])
                boss_max_phase = int(k_hud['total_waves'])
                boss_hp = int(k_hud['hp'])
                boss_max_hp = max(1, int(k_hud['max_hp']))
                boss_ward = False

        primers_arr = []
        for tid, pr in list(self._force_primers.items()):
            rem = float(pr.get('expires_at') or 0.0) - now
            if rem <= 0.0:
                continue
            label = PRIMER_SPELL_LABELS.get(int(pr.get('spell_id') or 0), 'FORCE PRIMER')
            primers_arr.append([int(tid), label[:24], round(rem, 1)])

        carrier_hid = int((self.relic_rift or {}).get('carrier_id') or 0) if (self.relic_rift and self.relic_rift.get('active')) else 0
        is_ship = sandbox_mod.is_ship_zone(self.zone.zone_id)
        ship_infos = {
            (c.get('guest') or {}).get('name') or c.get('name'): self._ship_instance_for(
                (c.get('guest') or {}).get('name') or c.get('name')
            )
            for c in clients
            if (c.get('guest') or {}).get('name') or c.get('name')
        } if is_ship else {}
        fp_arr = []
        for c in clients:
            gid = int((c.get('guest') or {}).get('id') or 0)
            if gid <= 0:
                continue
            obj = by_id.get(gid) or {}
            cur_fp = int(obj.get('fp') if obj.get('fp') is not None else 0)
            max_fp = int(obj.get('maxfp') if obj.get('maxfp') is not None else 0)
            if max_fp > 0:
                fp_arr.append([gid, cur_fp, max_fp])

        dirty = []
        for c in clients:
            cid = c.get('id')
            g = c.get('guest') or {}
            gname = g.get('name') or c.get('name')
            if cid is None or not gname:
                continue
            gpos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
            in_sanc = self._is_in_sanctuary(gname, gpos, now)
            my_party = self._party_of(gname)
            my_prec = self._ensure_player(gname)
            my_ship = ship_infos.get(gname) if is_ship else None
            pt_ids = []
            pv_ids = []
            for oc in clients:
                og = oc.get('guest') or {}
                ogid = int(og.get('id') or 0)
                oname = og.get('name') or oc.get('name')
                if ogid <= 0 or not oname:
                    continue
                if is_ship and my_ship is not None:
                    oship = ship_infos.get(oname)
                    if oship is None or int(oship['phase_id']) != int(my_ship['phase_id']):
                        continue
                oparty = self._party_of(oname)
                if my_party and oparty and my_party['id'] == oparty['id']:
                    pt_ids.append(ogid)
                    continue
                if oname == gname:
                    continue
                oprec = self._ensure_player(oname)
                opos = og.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
                oin_sanc = self._is_in_sanctuary(oname, opos, now)
                pvp_hostile, _ = self._is_pvp_pair_hostile(
                    my_prec, oprec, same_party=False, in_sanctuary=(in_sanc or oin_sanc),
                )
                if pvp_hostile:
                    pv_ids.append(ogid)

            ot_c = ot
            od_c = od
            fp_arr_c = fp_arr
            if is_ship and my_ship is not None:
                dest_id = my_ship['ship_planet']
                dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
                short_map = {
                    'fp_enclave': 'Enclave Siege',
                    'raid_leviathan': 'Leviathan',
                    'raid_star_forge': 'Star Forge',
                    'raid_ravager': 'The Ravager',
                    'raid_trayus': 'Trayus Core',
                    'raid_revan': 'Echo of Revan',
                    'liv_m99aa': 'Mandalore HQ',
                    '402dxn': 'Dxun Camp',
                    '301nar': 'Nar Shaddaa',
                    '501ond': 'Onderon Iziz',
                    '201tel': 'Telos Station',
                }
                if dest_id in short_map:
                    dest_short = short_map[dest_id]
                elif dest_spec:
                    dest_short = dest_spec.planet
                else:
                    dest_short = dest_id
                hshort = str(my_ship.get('hull_short') or 'Ebon Hawk')[:12]
                if my_ship['mode'] == 'party':
                    ot_c = f"{my_ship['owner'][:11]}'s {hshort} (Party)"[:32]
                elif my_ship['mode'] == 'visitor':
                    ot_c = f"{my_ship['owner'][:11]}'s {hshort} (Guest)"[:32]
                else:
                    ot_c = f"{gname[:11]}'s {hshort} (Solo)"[:32]
                od_c = f"Course: {dest_short[:15]} -> Ramp"[:32]
                fp_arr_c = []
                for oc in clients:
                    og = oc.get('guest') or {}
                    ogid = int(og.get('id') or 0)
                    oname = og.get('name') or oc.get('name')
                    if ogid <= 0 or not oname:
                        continue
                    oship = ship_infos.get(oname)
                    if oship is None or int(oship['phase_id']) != int(my_ship['phase_id']):
                        continue
                    obj = by_id.get(ogid) or {}
                    cur_fp = int(obj.get('fp') if obj.get('fp') is not None else 0)
                    max_fp = int(obj.get('maxfp') if obj.get('maxfp') is not None else 0)
                    if max_fp > 0:
                        fp_arr_c.append([ogid, cur_fp, max_fp])

            ba_c = boss_active
            bn_c = boss_name
            bp_c = int(boss_phase)
            bm_c = int(boss_max_phase)
            bh_c = int(boss_hp)
            bx_c = int(boss_max_hp)
            bw_c = boss_ward
            if not ba_c and hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
                p_hud = self.holodeck_mgr.active_boss_hud(gname, by_id=by_id)
                if p_hud is not None:
                    ba_c = True
                    bn_c = p_hud['name']
                    bp_c = p_hud['wave']
                    bm_c = p_hud['total_waves']
                    bh_c = p_hud['hp']
                    bx_c = p_hud['max_hp']
                    bw_c = p_hud['ward_active']

            payload = {
                'ba': ba_c,
                'bn': bn_c,
                'bp': bp_c,
                'bm': bm_c,
                'bh': bh_c,
                'bx': bx_c,
                'bw': bw_c,
                'ot': ot_c[:48],
                'od': od_c[:96],
                'sn': bool(in_sanc and not is_ship),
                'cr': carrier_hid,
                'pt': pt_ids[:8],
                'pv': pv_ids[:12],
                'fp': fp_arr_c[:8],
                'pr': primers_arr[:6],
            }
            update = hud_delivery.pending(self._last_hud_sent, int(cid), payload, now)
            if update is not None:
                dirty.append(update)
        hud_delivery.send(self, dirty, now, roster=clients if roster is None else roster)

    def _raid_level_block(self, dest_id: str, speaker: str, actor_c, names=None) -> bool:
        if not self.config.enforce_raid_level_gate:
            return False
        gmode = str(self.config.galaxy_mode or 'k1').lower()
        endgame_lv50 = gmode in ('combined', 'k2')
        raid_reqs = {
            'raid_star_forge': (50 if endgame_lv50 else 20, 'The Star Forge'),
            'raid_ravager': (50, 'The Ravager'),
            'raid_trayus': (50, 'Malachor V - Trayus Core'),
            'raid_revan': (50, 'Korriban Secret Tomb (Revan)'),
        }
        if dest_id not in raid_reqs:
            return False
        req_lvl, raid_title = raid_reqs[dest_id]
        try:
            net = self.host.state('netstatus')
            live_clients = (net or {}).get('clients') or ()
        except RuntimeError:
            live_clients = ()
        check_names = list(names or ()) or [speaker]
        under = []
        for pname in check_names:
            ge = self._find_guest_by_name(live_clients, pname)
            if ge is None and actor_c is not None and pname.lower() == str(speaker or '').lower():
                ge = actor_c
            if ge is not None:
                lvl = self._effective_level(ge)
            else:
                pr = self._ensure_player(pname)
                lvl = max(int(pr.get('last_level') or 1), d20_level_from_xp(int(pr.get('xp_granted') or 0)))
            if lvl < req_lvl:
                under.append(f'{pname} (Lv {lvl})')
        if under:
            self._say_to_player(
                speaker,
                actor_c,
                f"[RAID GATE] {raid_title} is tuned for Level {req_lvl} heroes! Under-leveled: {', '.join(under)}.",
            )
            return True
        return False

    def _star_forge_level_block(self, speaker: str, actor_c, names=None) -> bool:
        return self._raid_level_block('raid_star_forge', speaker, actor_c, names)

    def _raid_attunement_block(self, dest_id: str, speaker: str, actor_c, names=None) -> bool:
        blk, msg = raids_mod.check_raid_attunement_gate(self, dest_id, speaker, actor_c, names)
        if blk and msg:
            self._say_to_player(speaker, actor_c, msg)
        return blk

    def _handle_ops_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        rest = ' '.join(parts[1:]).strip()
        if sub in ('status', 'info', 'roster'):
            self._say(self.ops_mgr.status(speaker))
            return self.ops_mgr.ops_of(speaker)
        if sub == 'create':
            ok, msg = self.ops_mgr.create(self, speaker)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        if sub == 'invite':
            _, msg = self.ops_mgr.invite(self, speaker, rest, clients)
            self._say(msg)
            return self.ops_mgr.ops_of(speaker)
        if sub in ('accept', 'join'):
            ok, msg = self.ops_mgr.accept(self, speaker)
            self._say(msg)
            if ok:
                if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                    ops_grp = self.ops_mgr.ops_of(speaker)
                    ops_members = list(self.ops_mgr.members_of(ops_grp)) if ops_grp else [speaker]
                    self.merc_mgr.enforce_party_cap(self, ops_members, reason=f'{speaker} joined Ops')
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        if sub == 'leave':
            ok, msg, _ = self.ops_mgr.leave(speaker)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return None
        if sub == 'kick':
            ok, msg = self.ops_mgr.kick(speaker, rest)
            self._say(msg)
            if ok:
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force=True)
            return self.ops_mgr.ops_of(speaker)
        self._say(f"{speaker}: use '!ops [status|create|invite <p>|accept|leave|kick <p>]' or '!o <msg>'.")
        return None

    @travel_profiles.guarded
    def _chart_ebon_hawk_course(self, speaker, dest_zone_id: str, clients=None) -> bool:
        if admission.service_blocked(self, speaker):
            return False
        dest_id = str(dest_zone_id or '').strip().lower()
        spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
        actor_c = self._find_guest_by_name(clients, speaker) if clients else None
        if spec is None or (dest_id not in sandbox_mod.PLANET_SPACEPORT.values() and spec.kind not in ('flashpoint', 'raid')):
            self._say_to_player(speaker, actor_c, f"{speaker}: Ebon Hawk can only chart Spaceports, Flashpoints, or Raids (not '{dest_zone_id}').")
            return False
        if self.config.galaxy_mode == 'k1' and spec.game_id == 'k2':
            self._say_to_player(speaker, actor_c, f"[GALAXY MODE] {speaker}: KotOR II worlds ({dest_id}) require a Combined or KotOR II server.")
            return False
        if self.config.galaxy_mode == 'k2' and spec.game_id == 'k1':
            self._say_to_player(speaker, actor_c, f"[GALAXY MODE] {speaker}: KotOR I worlds ({dest_id}) require a Combined or KotOR I server.")
            return False
        if not (sandbox_mod.zone_installed(self.game_dir, dest_id) or sandbox_mod.zone_installed(self.root, dest_id)):
            self._say_to_player(speaker, actor_c, f"{speaker}: '{spec.label}' is not installed on this server.")
            return False
        sinfo = self._ship_instance_for(speaker, refresh_owner=True)
        if not sinfo['is_captain']:
            self._say_to_player(
                speaker,
                actor_c,
                f"[EBON HAWK] Only Party Leader {sinfo['owner']} can plot hyperspace jumps on {sinfo['owner']}'s Ebon Hawk.",
            )
            return False
        party = self._party_of(speaker)
        names = list(party.get('members') or ()) if party else [speaker]
        if speaker not in names:
            names.append(speaker)
        for member in names:
            travel_profiles.read(self, member)
        if dest_id in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(dest_id, speaker, actor_c, names):
            return False
        if self._raid_attunement_block(dest_id, speaker, actor_c, names):
            return False
        for pname in names:
            prec = self._ensure_player(pname, mark_dirty=True)
            prec['ship_planet'] = dest_id
        travel_profiles.save(self, names)
        actor_gid = int((actor_c or {}).get('guest', {}).get('id') or 0)
        if actor_gid > 0:
            try:
                self._sandbox_op('vfx', 1011, actor_gid)
            except RuntimeError:
                pass
        self._say_to_ship(speaker, f"[EBON HAWK] Course plotted to {spec.label}! Walk down the Boarding Ramp to disembark.")
        return True

    @travel_profiles.guarded
    def _open_galaxy_map_menu(self, cid: int, pname: str, guest, clients, *, page: int = 1):
        sinfo = self._ship_instance_for(pname, refresh_owner=True)
        cur_dest = sinfo['ship_planet']
        cur_spec = sandbox_mod.ZONE_BY_ID.get(cur_dest)
        cur_lbl = (cur_spec.label if cur_spec else cur_dest)[:36]
        if not sinfo['is_captain']:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - NAV CONSOLE',
                'text': (
                    f"Ship: {sinfo['owner']}'s Ebon Hawk\n"
                    f"Plotted Course: {cur_lbl}\n\n"
                    f"Only Party Leader {sinfo['owner']} can chart hyperspace jumps."
                ),
                'rows': [
                    '1. Refresh Plotted Course',
                    '2. Galactic War Map (>Conquest)',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
                lambda c=int(cid), p=pname, g=guest: comlink_mod.open_conquest_map_menu(self, c, p, g, page=0),
            ]
            self.send_remote_menu(int(cid), spec, transit.ship_actions(self, guest, callbacks))
            return
        ship_hdr = "Your Ebon Hawk (Party)" if sinfo['mode'] == 'party' else "Your Ebon Hawk (Solo)"
        has_k2 = str(self.config.galaxy_mode or 'k1').lower() in ('combined', 'k2')
        if has_k2 and page == 5:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - LV50 ENDGAME',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSith Triumvirate & Secret Tomb Lv 50 Raids:',
                'rows': [
                    '1. Raid: The Ravager - Nihilus (Lv50)',
                    '2. Raid: Trayus Core - Sion/Traya (50)',
                    '3. Raid: Secret Tomb - Revan (Lv 50)',
                    '4. << KotOR II Worlds',
                    '5. Galactic War Map (>Conquest)',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_ravager', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_trayus', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_revan', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=4),
                lambda c=int(cid), p=pname, g=guest: comlink_mod.open_conquest_map_menu(self, c, p, g, page=0),
            ]
        elif has_k2 and page == 4:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - K2 & TRIUMVIRATE',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nPlot KotOR II Frontier Worlds or advance to Lv 50 Triumvirate Raids:',
                'rows': [
                    '1. Fly to Nar Shaddaa (301nar)',
                    '2. Fly to Dxun Camp (402dxn)',
                    '3. Fly to Onderon Iziz (501ond)',
                    '4. Sith Triumvirate & Revan (Lv50) >>',
                    '5. << Co-Op Flashpoints & Raids',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '301nar', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '402dxn', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, '501ond', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=5),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=3),
            ]
        elif page == 3:
            sf_row = '3. Raid: The Star Forge (Lv 50 Malak)' if has_k2 else '3. Raid: The Star Forge (Lv 20 Endgame)'
            nav_row4 = '4. K2 Worlds & Lv 50 Raids >>' if has_k2 else '4. Galactic War Map (>Conquest)'
            nav_cb4 = (
                (lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=4))
                if has_k2
                else (lambda c=int(cid), p=pname, g=guest: comlink_mod.open_conquest_map_menu(self, c, p, g, page=0))
            )
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - CO-OP RAIDS',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSelect Co-Op Flashpoint or Raid Operation, then use the Boarding Ramp:',
                'rows': [
                    '1. Flashpoint: Enclave Siege',
                    '2. Raid: Interdictor Leviathan (Malak)',
                    sf_row,
                    nav_row4,
                    '5. << Core Worlds',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'fp_enclave', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_leviathan', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'raid_star_forge', cl),
                nav_cb4,
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
            ]
        elif page == 2:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - OUTER RIM',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nSelect Outer Rim destination, or continue to Co-Op Raids:',
                'rows': [
                    '1. Fly to Korriban (Dreshdae)',
                    '2. Fly to Kashyyyk (Czerka Port)',
                    '3. Fly to Taris (Upper City)',
                    '4. Fly to Lehon (Rakatan Beach)',
                    '5. Co-Op Flashpoints & Raids >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'korr_m33aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'kas_m22aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'tar_m02aa', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'unk_m41aa', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=3),
            ]
        else:
            spec = {
                'button': 'Galaxy Map',
                'title': 'EBON HAWK - GALAXY MAP',
                'text': f'{ship_hdr}\nPlotted Course: {cur_lbl}\n\nPlot hyperspace coordinates, then walk down the Boarding Ramp to land:',
                'rows': [
                    '1. Fly to Manaan (Docking Bay)',
                    '2. Fly to Tatooine (Docking Bay)',
                    '3. Fly to Dantooine (Enclave Pad)',
                    '4. Fly to Mandalore Sector (War-Station)',
                    '5. Outer Rim & Raids >>',
                ],
                'back': 'Close',
            }
            callbacks = [
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'manm26ad', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'tat_m17ab', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'danm13', cl),
                lambda p=pname, cl=clients: self._chart_ebon_hawk_course(p, 'liv_m99aa', cl),
                lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=2),
            ]
        self.send_remote_menu(int(cid), spec, transit.ship_actions(self, guest, callbacks))

    @travel_profiles.guarded
    def _travel_to_zone(
        self,
        speaker,
        target_zone,
        *,
        guest_entry=None,
        bypass_cross_planet_check=False,
        entry_waypoint='',
    ):
        if not self._may_prepare_travel(speaker, guest_entry):
            return False
        spec_z = sandbox_mod.resolve_zone(target_zone)
        zid = spec_z.zone_id if spec_z is not None else str(target_zone or '').strip().lower()
        if zid not in sandbox_mod.ZONE_BY_ID:
            self._say(f"{speaker}: unknown zone '{target_zone}'.")
            return False
        dest_spec = sandbox_mod.ZONE_BY_ID[zid]
        if self.config.galaxy_mode == 'k1' and dest_spec.game_id == 'k2':
            self._say(f"[GALAXY MODE] {speaker}: KotOR II worlds ({zid}) require a Combined or KotOR II server.")
            return False
        if self.config.galaxy_mode == 'k2' and dest_spec.game_id == 'k1':
            self._say(f"[GALAXY MODE] {speaker}: KotOR I worlds ({zid}) require a Combined or KotOR I server.")
            return False
        if not (sandbox_mod.zone_installed(self.game_dir, zid) or sandbox_mod.zone_installed(self.root, zid)):
            self._say(f"{speaker}: zone '{zid}' is not installed on this server.")
            return False
        if zid == self.zone.zone_id:
            self._say(f"{speaker}: already stationed on {self.zone.label}.")
            return False
        spaceport_ids = set(sandbox_mod.PLANET_SPACEPORT.values())
        inter_epoch_ferry = (
            self.config.galaxy_mode == 'combined'
            and dest_spec.game_id != self.zone.game_id
            and self.zone.zone_id in spaceport_ids
            and zid in spaceport_ids
        )
        ok_route, route_reason = (True, 'inter_epoch_ferry') if (bypass_cross_planet_check or inter_epoch_ferry) else sandbox_mod.validate_travel_route(self.zone.zone_id, zid)
        if not ok_route:
            if route_reason == 'need_spaceport':
                sp_id = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, sandbox_mod.DEFAULT_HUB_ZONE_ID)
                self._say(
                    f"[EBON HAWK REQUIRED] {speaker}: return to your planet's Spaceport "
                    "(by Local Transit) before boarding the Ebon Hawk."
                )
            elif route_reason == 'ship_lands_at_spaceport':
                self._say(
                    f"[EBON HAWK REQUIRED] {speaker}: the Ebon Hawk can only dock at planetary Spaceports, "
                    f"Flashpoints, or Raids — land at a Spaceport first."
                )
            else:
                sp_id = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, '')
                if sp_id and sp_id == self.zone.zone_id:
                    self._say(
                        f"[EBON HAWK REQUIRED] {speaker}: cannot teleport across planets! "
                        "Board the Ebon Hawk at the Boarding Hatch and use the Galaxy Map."
                    )
                else:
                    hint = f"Return to {sp_id} and board the Ebon Hawk" if sp_id else "Board the Ebon Hawk"
                    self._say(
                        f"[EBON HAWK REQUIRED] {speaker}: no cross-planet teleporting! "
                        f"{hint}, plot a course at the Galaxy Map, then take the Boarding Ramp."
                    )
            return False
        travel_profiles.read(self, speaker)
        participants = [speaker]
        if zid in ('raid_star_forge', 'raid_ravager', 'raid_trayus', 'raid_revan') and self._raid_level_block(zid, speaker, guest_entry, [speaker]):
            return False
        if self._raid_attunement_block(zid, speaker, guest_entry, [speaker]):
            return False
        if sandbox_mod.is_ship_zone(zid):
            sinfo = self._ship_instance_for(speaker, refresh_owner=True)
            prec = self._ensure_player(speaker, mark_dirty=True)
            hull_label = sinfo.get('hull_name') or 'Ebon Hawk'
            target_hull = sandbox_mod.SHIP_HULL_BY_ZONE_ID.get(zid)
            staged_orbit = fleet_mod.staged_orbit_for(
                self._ensure_player(sinfo['owner']),
                target_hull.key if target_hull is not None else '',
            )
            if sinfo['is_captain']:
                dock_z = staged_orbit or (
                    self.zone.zone_id
                    if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values()
                    else (sinfo.get('ship_planet') or 'danm13')
                )
                prec['ship_planet'] = dock_z
                action_msg = (
                    f"boarding {speaker}'s {hull_label} ({sinfo['mode'].title()})"
                    if sinfo['mode'] == 'party'
                    else f"boarding your solo {hull_label}"
                )
            else:
                owner = sinfo['owner']
                owner_prec = self._ensure_player(owner)
                existing_dest = staged_orbit or str(owner_prec.get('ship_planet') or '').strip().lower()
                if not existing_dest or existing_dest not in sandbox_mod.ZONE_BY_ID:
                    dock_z = self.zone.zone_id if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'danm13'
                    owner_prec['ship_planet'] = dock_z
                    self._dirty_players.add(owner)
                    participants.append(owner)
                    prec['ship_planet'] = dock_z
                else:
                    prec['ship_planet'] = existing_dest
                action_msg = f"walking onto {owner}'s {hull_label}"
            self._dirty_players.add(speaker)
        elif sandbox_mod.is_ship_zone(self.zone.zone_id):
            prec = self._ensure_player(speaker, mark_dirty=True)
            if self.transfer_callback is None or guest_entry is None:
                prec['ship_planet'] = zid if zid in sandbox_mod.PLANET_SPACEPORT.values() else 'danm13'
                prec['visiting_ship_owner'] = ''
            self._dirty_players.add(speaker)
            action_msg = f"disembarking at {sandbox_mod.ZONE_BY_ID[zid].label}"
        else:
            prec = self._ensure_player(speaker)
            action_msg = f"taking local transit to {sandbox_mod.ZONE_BY_ID[zid].label}"
        clean_entry_wp = re.sub(r'[^a-z0-9_.-]', '', str(entry_waypoint or '').strip().lower())[:64]
        prec = self._ensure_player(speaker, mark_dirty=True)
        if clean_entry_wp and not sandbox_mod.is_ship_zone(zid):
            prec['pending_entry_zone'] = zid
            prec['pending_entry_waypoint'] = clean_entry_wp
        else:
            prec['pending_entry_zone'] = ''
            prec['pending_entry_waypoint'] = ''
        self._dirty_players.add(speaker)
        if self.transfer_callback is not None and guest_entry is not None:
            # Only redirect_guest and successful eviction may retire source encounters.
            travel_profiles.save(self, participants)
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._say_to_player(speaker, guest_entry, f"[TRAVEL] {speaker} {action_msg}...")
            else:
                self._say(f"[TRAVEL] {speaker} {action_msg}...")
            ok = bool(self.transfer_callback(self, guest_entry, zid))
            return ok
        travel_profiles.save(self, participants)
        if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
            self.holodeck_mgr.cleanup(self)
        self._say(f"[TRAVEL] {speaker} departing to {sandbox_mod.ZONE_BY_ID[zid].label}...")
        mod_target = dest_spec.engine_module
        try:
            self.host.cmd(f'warp {mod_target}')
        except RuntimeError as err:
            self._say(f"[SHUTTLE] Warp failed: {err}")
            return False
        deadline = time.monotonic() + 45.0
        while time.monotonic() < deadline:
            st = self.host.state('dumpstate')
            if st.get('paused'):
                try:
                    self.host.cmd('key Space')
                except RuntimeError:
                    pass
            if str(st.get('module') or '').strip().lower() == mod_target.lower() and st.get('screen') == 'in_game':
                break
            time.sleep(0.25)
        self.zone = sandbox_mod.ZONE_BY_ID[zid]
        self.flashpoint = None
        self.terminals = {}
        self._pending_menus.clear()
        self._last_hud_sent.clear()
        self.camps = []
        self.patrols = []
        self.boss = None
        self.hub_legends = {}
        self._pending_greetings = {}
        self._npc_focus = {}
        self.roaming_bots = {}
        self.container_timers = {}
        self.trials = {}
        self.hidden_spawns = {}
        self.quest_broker = None
        self.board_offers = []
        self.dq_spawns = {}
        self.zone_consignment_vendor = None
        self.zone_player_vendors = {}
        for prec in self.players.values():
            prec['district'] = ''
        self.travels_completed += 1
        self.initialize_world()
        if clean_entry_wp and guest_entry is not None:
            wp_pos = (getattr(self, '_entry_waypoints', None) or {}).get(clean_entry_wp)
            cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
            tref = str(int(cid)) if cid is not None else speaker
            if wp_pos is not None:
                safe_wp = self._resolve_walkmesh_entry_point(wp_pos, clearance=0.75)
                if safe_wp is not None:
                    self._move_guest(tref, safe_wp)
        prec = self._ensure_player(speaker)
        prec['pending_entry_zone'] = ''
        prec['pending_entry_waypoint'] = ''
        self._say(f"[SHUTTLE ARRIVED] Welcome to {self.zone.label}!")
        return True
