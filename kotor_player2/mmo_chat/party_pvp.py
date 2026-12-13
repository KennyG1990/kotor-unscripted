"""Parties, rallies, alignment, PvP flags, sanctuaries and damage records."""
from __future__ import annotations

import math
import time
from .. import conquest as conquest_mod
from .. import factions as factions_mod
from .. import sandbox as sandbox_mod
from ..mmo_server import party_changes, party_identity, party_restore


class PartyAndPvpMixin:
    """Parties, rallies, alignment, PvP flags, sanctuaries and damage records."""

    @staticmethod
    def _alignment_band(val: int) -> str:
        aval = int(val)
        if aval >= 65:
            return 'Light'
        if aval <= 35:
            return 'Dark'
        return 'Neutral'

    @staticmethod
    def _pvp_order_for_faction_id(fid: str) -> str:
        low = str(fid or '').strip().lower()
        if low == 'jedi_order':
            return 'jedi'
        if low == 'sith_academy':
            return 'sith'
        if low in factions_mod.FACTION_BY_ID:
            return low
        return 'none'

    @classmethod
    def _pvp_order_of(cls, prec: dict) -> str:
        fid = conquest_mod.player_primary_faction(prec or {})
        return cls._pvp_order_for_faction_id(fid)

    def _is_beacon_contestant(self, gname: str, now: float | None = None) -> bool:
        ts = time.monotonic() if now is None else float(now)
        until = float((getattr(self, '_beacon_contestant_until', None) or {}).get(gname, 0.0))
        return ts < until

    def _set_beacon_contestant(self, pname: str, guest_entry: dict | None, on: bool, duration: float = 300.0) -> None:
        if not pname:
            return
        now = time.monotonic()
        store = getattr(self, '_beacon_contestant_until', None)
        if not isinstance(store, dict):
            store = {}
            self._beacon_contestant_until = store
        if on:
            store[pname] = now + max(1.0, float(duration))
        else:
            store.pop(pname, None)
        cid = guest_entry.get('id') if isinstance(guest_entry, dict) else None
        tref = str(int(cid)) if cid is not None else pname
        try:
            self._sandbox_op('pvp', 'contest', tref, 1 if on else 0)
            if hasattr(self, '_synced_contestant'):
                self._synced_contestant[pname] = bool(on)
        except RuntimeError:
            pass

    def _is_pvp_pair_hostile(
        self,
        prec_a: dict,
        prec_b: dict,
        *,
        same_party: bool = False,
        in_sanctuary: bool = False,
        server_pvp_enabled=None,
        contestant_a: bool = False,
        contestant_b: bool = False,
    ):
        if same_party or in_sanctuary:
            return (False, 'safe')
        fid_a = conquest_mod.player_primary_faction(prec_a or {})
        fid_b = conquest_mod.player_primary_faction(prec_b or {})
        oa = self._pvp_order_for_faction_id(fid_a)
        ob = self._pvp_order_for_faction_id(fid_b)
        if fid_a and fid_b and fid_a != fid_b:
            if factions_mod.are_factions_rival(fid_a, fid_b):
                reason = 'order_war' if {fid_a, fid_b} == {'jedi_order', 'sith_academy'} else 'faction_war'
                return (True, reason)
            if contestant_a or contestant_b or bool((prec_a or {}).get('beacon_contestant')) or bool((prec_b or {}).get('beacon_contestant')):
                return (True, 'beacon_war')
        align_a = int((prec_a or {}).get('alignment', 50))
        align_b = int((prec_b or {}).get('alignment', 50))
        opt_a = bool((prec_a or {}).get('pvp_align', False))
        opt_b = bool((prec_b or {}).get('pvp_align', False))
        a_light = (oa == 'jedi') or (opt_a and align_a >= 65)
        a_dark = (oa == 'sith') or (opt_a and align_a <= 35)
        b_light = (ob == 'jedi') or (opt_b and align_b >= 65)
        b_dark = (ob == 'sith') or (opt_b and align_b <= 35)
        if (a_light and b_dark) or (a_dark and b_light):
            return (True, 'order_war' if (oa != 'none' and ob != 'none') else 'force_war')
        if server_pvp_enabled is None:
            server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
        else:
            server_pvp = bool(server_pvp_enabled)
        if server_pvp:
            return (True, 'open_world_pvp')
        if bool((prec_a or {}).get('pvp_ffa', False)) and bool((prec_b or {}).get('pvp_ffa', False)):
            return (True, 'ffa')
        return (False, 'pve')

    def _party_of(self, gname):
        for p in self.parties.values():
            if gname in p.get('members', ()):
                return p
        return None

    def _zone_is_safe(self) -> bool:
        return bool(
            self.zone.is_safe_zone
            and not self._zone_has_default_hostiles
            and self.zone.kind not in ('flashpoint', 'raid')
        )

    def _is_in_sanctuary(self, gname, gpos, now) -> bool:
        if self.zone.kind in ('flashpoint', 'raid'):
            return False
        if now < float(self._medbay_grace_until.get(gname, 0.0)):
            return True
        if self._zone_is_safe():
            return True
        if str(getattr(self.zone, 'zone_id', '') or '').lower() == '501ond':
            hub_pt = (getattr(self, 'districts', None) or {}).get('hub_plaza')
            if isinstance(hub_pt, (list, tuple)) and len(hub_pt) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                if math.hypot(float(gpos[0]) - float(hub_pt[0]), float(gpos[1]) - float(hub_pt[1])) <= 14.0:
                    return True
        return False

    def _sync_guest_party_and_pvp(self, clients, now, *, force=False, force_names=()):
        force_set = set(force_names or ())
        for c in clients or ():
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            tref = str(int(cid)) if cid is not None else gname
            prec = self._ensure_player(gname)
            do_force = force or (gname in force_set)

            align = max(0, min(100, int(prec.get('alignment', 50))))
            raw_live_align = g.get('alignment')
            if (
                gname in self._synced_align
                and not do_force
                and align == self._synced_align[gname]
                and isinstance(raw_live_align, (int, float))
                and not isinstance(raw_live_align, bool)
            ):
                live_align = max(0, min(100, int(raw_live_align)))
                if live_align != self._synced_align[gname]:
                    prec['alignment'] = live_align
                    align = live_align
                    self._synced_align[gname] = live_align
                    self._dirty_players.add(gname)
                    self._save_players(names=[gname])
            if do_force or self._synced_align.get(gname) != align:
                try:
                    self._sandbox_op('set_alignment', tref, align)
                    self._synced_align[gname] = align
                except RuntimeError:
                    pass

            party = self._party_of(gname)
            pid = int(party['id']) if party else 0
            if hasattr(self, 'ops_mgr'):
                pid = self.ops_mgr.effective_cpp_party_id(self, gname, pid)
            if do_force or self._synced_party.get(gname) != pid:
                try:
                    if pid > 0:
                        self._sandbox_op('party', 'set', pid, tref)
                    else:
                        self._sandbox_op('party', 'clear', tref)
                    self._synced_party[gname] = pid
                except RuntimeError:
                    pass

            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                phase_id = int(self._ship_instance_for(gname)['phase_id'])
                if do_force or self._synced_phase.get(gname) != phase_id:
                    try:
                        self._sandbox_op('phase', 'set', tref, phase_id)
                        self._synced_phase[gname] = phase_id
                    except RuntimeError:
                        pass

            gpos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
            sanc = self._is_in_sanctuary(gname, gpos, now)
            if do_force or self._synced_sanctuary.get(gname) != sanc:
                try:
                    self._sandbox_op('pvp', 'sanctuary', tref, 1 if sanc else 0)
                    self._synced_sanctuary[gname] = sanc
                except RuntimeError:
                    pass

            server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
            ffa = bool(prec.get('pvp_ffa', False)) or server_pvp
            if do_force or self._synced_ffa.get(gname) != ffa:
                try:
                    self._sandbox_op('pvp', 'ffa', tref, 1 if ffa else 0)
                    self._synced_ffa[gname] = ffa
                except RuntimeError:
                    pass

            pvp_order = self._pvp_order_of(prec)
            if do_force or self._synced_order.get(gname) != pvp_order:
                try:
                    self._sandbox_op('pvp', 'order', tref, pvp_order)
                    self._synced_order[gname] = pvp_order
                except RuntimeError:
                    pass

            align_pvp = bool(prec.get('pvp_align', False))
            if do_force or self._synced_align_pvp.get(gname) != align_pvp:
                try:
                    self._sandbox_op('pvp', 'align', tref, 1 if align_pvp else 0)
                    self._synced_align_pvp[gname] = align_pvp
                except RuntimeError:
                    pass

            grace_sent = getattr(self, '_zone_entry_grace_sent', None)
            if isinstance(grace_sent, set) and gname not in grace_sent and not self._zone_is_safe():
                grace_sent.add(gname)
                try:
                    self._sandbox_op('pvp', 'grace', tref, 15)
                except RuntimeError:
                    pass

            contest_on = self._is_beacon_contestant(gname, now)
            synced_cont = getattr(self, '_synced_contestant', None)
            if isinstance(synced_cont, dict) and (do_force or synced_cont.get(gname) != contest_on):
                try:
                    self._sandbox_op('pvp', 'contest', tref, 1 if contest_on else 0)
                    synced_cont[gname] = contest_on
                except RuntimeError:
                    pass

    def _leave_party_by_name(self, gname, *, clients=None, silent=False, evicting=False):
        party = self._party_of(gname)
        if not evicting and party_restore.paused(self, self.players.get(gname, {})):
            return None
        if not party:
            if not evicting:
                prec = self.players.get(gname)
                if isinstance(prec, dict) and (prec.get('party_id') or prec.get('party_leader')):
                    prec['party_id'] = 0
                    prec['party_leader'] = ''
                    self._dirty_players.add(gname)
                    self._save_players()
            return None
        if not evicting and not party_changes.commit(self, party, gname):
            self._say('[PARTY] Change paused. Gather the party in one area and check saved progress.')
            return None
        pid = party['id']
        members = party['members']
        if gname in members:
            members.remove(gname)
        tref = gname
        if clients is not None:
            ge = self._find_guest_by_name(clients, gname)
            if ge and ge.get('id') is not None:
                tref = str(int(ge['id']))
        try:
            self._sandbox_op('party', 'clear', tref)
        except RuntimeError:
            pass
        self._synced_party[gname] = 0
        if not members:
            self.parties.pop(pid, None)
            for target, invited in list(self.party_invites.items()):
                if invited == pid:
                    self.party_invites.pop(target)
        elif (not evicting) and party['leader'] == gname:
            party['leader'] = members[0]
        if not silent:
            if members:
                self._say(f"[PARTY] {gname} left Party #{pid} (Leader: {party['leader']}).")
            else:
                self._say(f"[PARTY] Party #{pid} disbanded.")
        return pid

    def _record_guest_damage(self, gname, gid, g, obj, by_id, clients, now):
        cur_hp = int(obj.get('hp') if isinstance(obj, dict) and obj.get('hp') is not None else (g.get('hp') or 0))
        prev_hp = self._prev_guest_hp.get(gname)
        self._prev_guest_hp[gname] = cur_hp
        if prev_hp is None or cur_hp >= prev_hp:
            return
        dmg = int(prev_hp - cur_hp)
        vpos = g.get('position') or (obj.get('pos') if isinstance(obj, dict) else None) or [0.0, 0.0, 0.0]
        attacker = ''
        if self.boss and self.boss.get('id'):
            bid = int(self.boss['id'])
            bobj = by_id.get(bid) or {}
            if not bobj.get('dead'):
                bpos = bobj.get('pos') or self.boss.get('anchor') or vpos
                if int(bobj.get('attackTarget') or bobj.get('target') or 0) == int(gid) or math.dist(vpos[:2], bpos[:2]) <= 24.0:
                    attacker = str(self.boss.get('name') or 'World Boss')
        if not attacker:
            best_d = 22.01
            for oid, cobj in by_id.items():
                if not isinstance(cobj, dict) or cobj.get('type') != 'creature' or cobj.get('dead'):
                    continue
                if oid == gid or not (cobj.get('hostile') or cobj.get('faction') == 1):
                    continue
                if int(cobj.get('attackTarget') or cobj.get('target') or 0) == int(gid):
                    attacker = str(cobj.get('name') or 'Hostile Enemy')
                    break
                cpos = cobj.get('pos')
                if isinstance(cpos, (list, tuple)) and len(cpos) >= 2:
                    d = math.dist(vpos[:2], cpos[:2])
                    if d < best_d:
                        best_d = d
                        attacker = str(cobj.get('name') or 'Hostile Enemy')
        if not attacker and self.boss and self.boss.get('name'):
            attacker = str(self.boss['name'])
        self._last_combat_hit[gname] = dict(
            attacker=attacker or 'Hostile Attack',
            dmg=dmg,
            at=now,
            zone=self.zone.label,
        )

    def _form_party(self, speaker, tref):
        party = party_identity.create(self, speaker)
        if party is None:
            self._say(f"{speaker}: Party creation paused. Check your saved party status.")
            return None
        try:
            self._sandbox_op('party', 'set', party['id'], tref)
            self._synced_party[speaker] = party['id']
        except RuntimeError:
            pass  # The normal party sync retries on the next tick.
        return party

    def _handle_party_command(self, speaker, guest_entry, arg, clients):
        parts = str(arg or '').strip().split()
        sub = parts[0].lower() if parts else 'status'
        rest = ' '.join(parts[1:]).strip()
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker

        if party_restore.paused(self, self.players.get(speaker, {})):
            self._say('[PARTY] Saved party needs operator review.')
            return None
        if sub in ('status', 'info'):
            party = self._party_of(speaker)
            if not party:
                self._say(f"{speaker}: Solo — click another player to invite them to a party.")
            else:
                self._say(f"[PARTY #{party['id']}] Leader: {party['leader']} | Members ({len(party['members'])}/4): {', '.join(party['members'])}")
            return party

        if sub == 'create':
            cur = self._party_of(speaker)
            if cur:
                self._say(f"{speaker}: already in Party #{cur['id']} ({', '.join(cur['members'])}).")
                return cur
            party = self._form_party(speaker, tref)
            if not party:
                return None
            pid = party['id']
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=(speaker,))
            self._say(f"[PARTY] {speaker} formed Party #{pid}!")
            return party

        if sub == 'invite':
            if not rest:
                self._say(f"{speaker}: name a player to invite.")
                return None
            party = self._party_of(speaker)
            if party and party['leader'] != speaker:
                self._say(f"{speaker}: only Party #{party['id']} leader ({party['leader']}) can invite.")
                return None
            if party and len(party['members']) >= 4:
                self._say(f"{speaker}: Party #{party['id']} is already full (4/4).")
                return None
            target_c = self._find_guest_by_name(clients, rest)
            if target_c is None and len(rest.strip()) >= 3:
                q = rest.strip().lower()
                pref_matches = [
                    c for c in clients
                    if str((c.get('guest') or {}).get('name') or c.get('name') or '').lower().startswith(q)
                ]
                if len(pref_matches) == 1:
                    target_c = pref_matches[0]
            if not target_c:
                self._say(f"{speaker}: no connected player matching '{rest}'.")
                return None
            tname = (target_c.get('guest') or {}).get('name') or target_c.get('name')
            if tname == speaker:
                self._say(f"{speaker}: you cannot invite yourself.")
                return None
            if self._party_of(tname) or party_restore.paused(self, self.players.get(tname, {})):
                self._say(f"{speaker}: {tname} is already in a custom party.")
                return None
            if not party:
                party = self._form_party(speaker, tref)
                if not party:
                    return None
            self.party_invites[tname] = party['id']
            self._say(f"[PARTY] {speaker} invited {tname} to Party #{party['id']}.")
            return party

        if sub in ('accept', 'join'):
            if self._party_of(speaker):
                self._say(f"{speaker}: leave your current party first.")
                return None
            pid = self.party_invites.get(speaker)
            if rest and pid is None:
                for p in self.parties.values():
                    if p['leader'].lower() == rest.lower():
                        break
            if pid is None or pid not in self.parties:
                self._say(f"{speaker}: no pending party invite.")
                return None
            party = self.parties[pid]
            if rest and party['leader'].lower() != rest.lower() and not party['leader'].lower().startswith(rest.lower()):
                self._say(f"{speaker}: your pending invite is from {party['leader']} (Party #{pid}), not '{rest}'.")
                return None
            if len(party['members']) >= 4:
                self.party_invites.pop(speaker, None)
                self._say(f"{speaker}: Party #{pid} is now full (4/4).")
                return None
            prev_dest = None
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                prev_dest = self._ship_instance_for(party['leader'])['ship_planet']
            if not party_changes.commit(self, party, speaker, joining=True, destination=prev_dest):
                self._say('[PARTY] Join paused. Check the full roster and saved progress.')
                return None
            self.party_invites.pop(speaker, None)
            party['members'].append(speaker)
            try:
                self._sandbox_op('party', 'set', pid, tref)
                self._sandbox_op('pvp', 'peace', tref)
                self._synced_party[speaker] = pid
            except RuntimeError:
                pass
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(party['members']))
            if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                self.merc_mgr.enforce_party_cap(self, party['members'], reason=f'{speaker} joined party')
            self._say(f"[PARTY] {speaker} joined Party #{pid} ({', '.join(party['members'])})!")
            return party

        if sub == 'leave':
            prev_party = self._party_of(speaker)
            prev_members = list(prev_party['members']) if prev_party else []
            prev_dest = (
                self._ship_instance_for(prev_party['leader'])['ship_planet']
                if (prev_party and sandbox_mod.is_ship_zone(self.zone.zone_id))
                else ''
            )
            pid = self._leave_party_by_name(speaker, clients=clients, silent=False)
            if pid is None:
                if not prev_party:
                    self._say(f"{speaker}: you are not in a custom party.")
            else:
                if prev_dest:
                    prec = self._ensure_player(speaker, mark_dirty=True)
                    prec['ship_planet'] = prev_dest
                    self._save_players()
                self._enforce_ship_access_on_membership_change(speaker, guest_entry, clients)
                if sandbox_mod.is_ship_zone(self.zone.zone_id):
                    self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(prev_members or [speaker]))
            return pid

        if sub == 'kick':
            party = self._party_of(speaker)
            if not party:
                self._say(f"{speaker}: you are not in a custom party.")
                return None
            if party['leader'] != speaker:
                self._say(f"{speaker}: only leader {party['leader']} can kick members.")
                return None
            if not rest or rest.lower() == speaker.lower():
                self._say(f"{speaker}: specify another party member to kick.")
                return None
            target_member = next((m for m in party['members'] if m.lower() == rest.lower()), None)
            if not target_member:
                self._say(f"{speaker}: '{rest}' is not in Party #{party['id']}.")
                return None
            prev_members = list(party['members'])
            prev_dest = (
                self._ship_instance_for(party['leader'])['ship_planet']
                if sandbox_mod.is_ship_zone(self.zone.zone_id)
                else ''
            )
            if self._leave_party_by_name(target_member, clients=clients, silent=True) is None:
                return None
            if prev_dest:
                mp = self._ensure_player(target_member, mark_dirty=True)
                mp['ship_planet'] = prev_dest
                self._save_players()
            t_guest = self._find_guest_by_name(clients, target_member)
            self._enforce_ship_access_on_membership_change(target_member, t_guest, clients)
            if sandbox_mod.is_ship_zone(self.zone.zone_id):
                self._sync_guest_party_and_pvp(clients, time.monotonic(), force_names=tuple(prev_members))
            self._say(f"[PARTY] {speaker} removed {target_member} from Party #{party['id']}.")
            return party

        self._say(f"{speaker}: that party action isn't available.")
        return None

    def _handle_rally_command(self, speaker, guest_entry, arg, clients, by_id, now):
        party = self._party_of(speaker)
        if not party or len(party['members']) < 2:
            self._say(f"{speaker}: a rally requires a custom party with at least 2 members.")
            return []
        g = guest_entry.get('guest') or {}
        if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
            self._say(f"{speaker}: cannot rally while incapacitated.")
            return []
        cd_left = float(self._rally_cd.get(speaker, 0.0)) - now
        if cd_left > 0.0:
            self._say(f"{speaker}: rally ready in {int(math.ceil(cd_left))}s.")
            return []
        spos = g.get('position') or self.districts.get('hub_plaza') or [0.0, 0.0, 0.0]
        target_filter = arg.strip().lower()
        healed = []
        for mname in party['members']:
            if target_filter and mname.lower() != target_filter and mname.lower() != speaker.lower():
                continue
            mc = self._find_guest_by_name(clients, mname)
            if not mc:
                continue
            if getattr(self.zone, 'kind', '') == 'raid' and self._raid_attunement_block(self.zone.zone_id, mname, mc, [mname]):
                continue
            mg = mc.get('guest') or {}
            mgid = mg.get('id')
            mcid = mc.get('id')
            if not mgid or mname in self._downed_players:
                continue
            mobj = by_id.get(mgid)
            cur_hp = int(mobj.get('hp') if isinstance(mobj, dict) and mobj.get('hp') is not None else (mg.get('hp') or 0))
            max_hp = int(mobj.get('maxhp') if isinstance(mobj, dict) and mobj.get('maxhp') is not None else (mg.get('maxHp') or mg.get('maxhp') or max(80, cur_hp)))
            if cur_hp <= 0:
                continue
            mpos = mg.get('position') or (mobj.get('pos') if isinstance(mobj, dict) else None) or spos
            if math.dist(spos[:2], mpos[:2]) > 22.0:
                continue
            boost = max(18, int(round(max(1, max_hp) * 0.45)))
            new_hp = min(max_hp, cur_hp + boost)
            mtref = str(int(mcid)) if mcid is not None else mname
            try:
                self._sandbox_op(
                    'move', mtref,
                    f'{float(mpos[0]):.2f}', f'{float(mpos[1]):.2f}', f'{float(mpos[2]):.2f}', int(new_hp),
                )
                try:
                    self.host.cmd(f'vfx 1011 {int(mgid)} - 2.0')
                except RuntimeError:
                    pass
                healed.append(f"{mname}({cur_hp}->{new_hp})")
            except RuntimeError:
                pass
        if healed:
            self._rally_cd[speaker] = now + 20.0
            self._say(f"[PARTY RALLY] {speaker} rallied Party #{party['id']}: {', '.join(healed)}!")
        else:
            self._say(f"{speaker}: no living party mates within 22m to rally.")
        return healed

    def _handle_align_command(self, speaker, guest_entry, arg):
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw = str(arg or '').strip().lower()
        if not raw:
            val = int(prec.get('alignment', 50))
            band = self._alignment_band(val)
            self._say(f"[ALIGNMENT] {speaker}: {band} ({val}/100) — Sworn Jedi vs Sith fight open-world PvP; unaffiliated players only join alignment PvP by choice.")
            return val
        if raw in ('light', 'l', 'jedi'):
            val = 85
        elif raw in ('dark', 'd', 'sith'):
            val = 15
        elif raw in ('neutral', 'n', 'gray', 'grey'):
            val = 50
        else:
            try:
                val = max(0, min(100, int(raw)))
            except ValueError:
                self._say(f"{speaker}: choose light, dark, neutral or 0..100.")
                return None
        prec['alignment'] = val
        self._dirty_players.add(speaker)
        if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
            self.bounty_mgr.evaluate_title_unlocks(prec)
        try:
            self._sandbox_op('set_alignment', tref, val)
            self._synced_align[speaker] = val
        except RuntimeError:
            pass
        self._save_players()
        band = self._alignment_band(val)
        order_now = self._pvp_order_of(prec)
        if order_now != 'none':
            status_note = f'Sworn Order PvP ({order_now.title()}) active'
        elif prec.get('pvp_align'):
            status_note = 'Alignment PvP ON outside sanctuary'
        else:
            status_note = "PvE safe until alignment PvP is switched on (or joining Jedi/Sith)"
        self._say(f"[ALIGNMENT] {speaker} attuned to {band} ({val}/100) — {status_note}.")
        return val

    def _handle_pvp_command(self, speaker, guest_entry, arg, now):
        prec = self._ensure_player(speaker)
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        raw = ' '.join(str(arg or '').strip().lower().split())
        if raw in ('align', 'alignment', 'align on', 'align 1', 'align enable', 'align off', 'align 0', 'align disable'):
            if raw.endswith((' on', ' 1', ' enable')):
                new_flag = True
            elif raw.endswith((' off', ' 0', ' disable')):
                new_flag = False
            else:
                new_flag = not bool(prec.get('pvp_align', False))
            prec['pvp_align'] = new_flag
            self._dirty_players.add(speaker)
            try:
                self._sandbox_op('pvp', 'align', tref, 1 if new_flag else 0)
                self._synced_align_pvp[speaker] = new_flag
            except RuntimeError:
                pass
            self._save_players()
            state_txt = 'opted INTO' if new_flag else 'opted OUT of'
            self._say(f"[PVP] {speaker} {state_txt} alignment PvP (Light>=65 vs Dark<=35 & rival Orders outside sanctuary).")
            return new_flag
        server_pvp = bool(getattr(getattr(self, 'config', None), 'pvp_enabled', False))
        if raw in ('on', '1', 'ffa', 'enable'):
            prec['pvp_ffa'] = True
            self._dirty_players.add(speaker)
            try:
                self._sandbox_op('pvp', 'ffa', tref, 1)
                self._synced_ffa[speaker] = True
            except RuntimeError:
                pass
            self._save_players()
            self._say(f"[PVP] {speaker} enabled mutual FFA PvP flag outside sanctuary.")
            return True
        if raw in ('off', '0', 'disable'):
            prec['pvp_ffa'] = False
            self._dirty_players.add(speaker)
            eff_ffa = server_pvp
            try:
                self._sandbox_op('pvp', 'ffa', tref, 1 if eff_ffa else 0)
                self._synced_ffa[speaker] = eff_ffa
            except RuntimeError:
                pass
            self._save_players()
            if server_pvp:
                self._say(f"[PVP] {speaker} cleared personal FFA flag, but Open-World Server PvP (--pvp) remains ON outside Sanctuaries.")
            else:
                self._say(f"[PVP] {speaker} disabled FFA PvP flag (Sworn Jedi vs Sith still fight; unaffiliated PvE stays safe unless alignment PvP is switched on).")
            return eff_ffa
        gpos = (guest_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        sanc = self._is_in_sanctuary(speaker, gpos, now)
        band = self._alignment_band(int(prec.get('alignment', 50)))
        order_now = self._pvp_order_of(prec)
        align_pvp = bool(prec.get('pvp_align', False))
        self._say(
            f"[PVP STATUS] {speaker}: {'Sanctuary' if sanc else 'Field'} | ServerPvP={'OPEN' if server_pvp else 'OPT-IN'} | Order={order_now} | Align {band}({int(prec.get('alignment', 50))}) "
            f"| AlignPvP={'ON' if align_pvp else 'OFF'} | FFA={'ON' if prec.get('pvp_ffa') else 'OFF'} "
            f"| K/D={int(prec.get('pvp_kills') or 0)}/{int(prec.get('pvp_deaths') or 0)} "
            f"| Bounty={int(prec.get('bounty_credits') or 0)}cr"
        )
        return bool(server_pvp or prec.get('pvp_ffa') or align_pvp or order_now != 'none')

    def _handle_peace_command(self, speaker, guest_entry, now):
        gpos = (guest_entry.get('guest') or {}).get('position') or [0.0, 0.0, 0.0]
        if not self._is_in_sanctuary(speaker, gpos, now):
            self._say(f"{speaker}: peace can only be called inside a Sanctuary / hub_plaza.")
            return False
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else speaker
        try:
            self._sandbox_op('pvp', 'peace', tref)
        except RuntimeError:
            pass
        self._say(f"[PEACE] {speaker} stood down from active PvP hostility.")
        return True
