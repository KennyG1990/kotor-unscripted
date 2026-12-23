"""Clicks on NPCs, terminals, chests and quest targets in the world."""
from __future__ import annotations

import math
from .. import destiny as destiny_mod
from .. import dynamic_quests as dq_mod
from .. import mmo_comlink as comlink_mod
from .. import mmo_crafting as craft_mod
from .. import mmo_ship_fleet as fleet_mod
from .. import mmo_vendors as vendors_mod
from .. import sandbox as sandbox_mod
from .. import settings_page
from ..mmo_server import admission, profile_refresh, transit, travel_profiles
from ..mmo_director import CHEST_LOOT_TABLE
from ..mmo_director import K2_CHEST_LOOT_TABLE
from ..mmo_director import is_unique_item


class InteractionsMixin:
    """Clicks on NPCs, terminals, chests and quest targets in the world."""

    def _same_dq_party(self, owner_name: str, actor_name: str) -> bool:
        o_clean = str(owner_name or '').strip()
        a_clean = str(actor_name or '').strip()
        if not o_clean or not a_clean:
            return False
        if o_clean.lower() == a_clean.lower():
            return True
        oparty = self._party_of(o_clean)
        cparty = self._party_of(a_clean)
        return bool(oparty is not None and cparty is not None and oparty['id'] == cparty['id'])

    def _resolve_dq_click_target(self, pname: str, guest, qid: str, clients):
        if admission.paused(self, pname):
            return None, None, None
        prec_self = self._ensure_player(pname, mark_dirty=False)
        q_self = next(
            (x for x in (prec_self.get('active_dynamic_quests') or [])
             if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')),
            None,
        )
        sp = self.dq_spawns.get(qid)
        if q_self is not None and (not isinstance(sp, dict) or not sp.get('owner') or sp.get('owner') == pname):
            return pname, guest, q_self
        if isinstance(sp, dict) and sp.get('owner'):
            owner_name = str(sp.get('owner') or '').strip()
            same_party = self._same_dq_party(owner_name, pname)
            if same_party:
                if admission.paused(self, owner_name):
                    return None, None, None
                oprec = self._ensure_player(owner_name, mark_dirty=True)
                oq = next(
                    (x for x in (oprec.get('active_dynamic_quests') or [])
                     if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')),
                    None,
                )
                if oq is not None:
                    owner_guest = guest if owner_name == pname else (self._find_guest_by_name(clients, owner_name) or guest)
                    return owner_name, owner_guest, oq
            if q_self is None:
                self._say_to_player(
                    pname,
                    guest,
                    f"[CONTRACT] Contract belongs to another spacer (belongs to {owner_name}).",
                )
                return None, None, None
        return pname, guest, q_self

    @travel_profiles.guarded
    def _ship_click(self, role, clients, ev):
        entry = transit.traveller_for_click(clients, ev)
        if not entry:
            return None
        name = entry['guest']['name']
        if role == 'ebon_ramp':
            if not self._may_prepare_ramp(name, entry, clients):
                return None
        elif not self._may_prepare_travel(name, entry):
            return None
        return entry

    @travel_profiles.guarded
    def _click_ship_info(self, name):
        return self._ship_instance_for(name, refresh_owner=True)

    def _poll_interactions(self, clients, by_id, now, *, polled_events=None):
        if polled_events is None:
            try:
                res = self._sandbox_op('interact_poll')
            except RuntimeError:
                return
            events = (res or {}).get('events') or ()
        else:
            events = polled_events or ()
        attempted_drops = set()
        for ev in events:
            if not isinstance(ev, dict):
                continue
            cid = ev.get('clientId')
            pname = str(ev.get('player') or '').strip()
            role = str(ev.get('role') or '').strip()
            if not pname or cid is None:
                continue
            if role in ('destiny_spend', 'destiny_enemy_consumed'):
                entry = next((c for c in clients if c.get('id') == cid), None)
                character = (entry or {}).get('guest') or {}
                if (not entry or admission.held(self, admission.character(entry))
                        or admission.service_blocked(self, admission.character(entry))
                        or entry.get('name', character.get('name')) != pname
                        or not character.get('id') or ev.get('actorId') != character['id']):
                    continue
                char_name = str(character.get('name') or pname)
                if role == 'destiny_spend':
                    mode = str(ev.get('action') or '').strip().lower()
                    alive = str(ev.get('tag') or 'alive').strip().lower() != 'dead'
                    try:
                        dist_m = float(ev.get('distance') or 0.0)
                    except (TypeError, ValueError):
                        dist_m = 0.0
                    self._handle_destiny_spend_event(
                        char_name, entry, mode, target_alive=alive, ally_distance_m=dist_m
                    )
                    destiny_mod.sync_destiny_to_engine(self, char_name, entry)
                else:
                    prec = self._ensure_player(char_name, mark_dirty=True)
                    if destiny_mod.consume_enemy_point(prec):
                        self._dirty_players.add(char_name)
                        self._save_players(names=[char_name])
                        self._say_to_player(char_name, entry, f"[DESTINY] {char_name}: Enemy claimed its Destiny Advantage against you.")
                    destiny_mod.sync_destiny_to_engine(self, char_name, entry)
                continue
            if role.startswith('event_chest_'):
                manager = getattr(self, 'event_mgr', None)
                event = manager.active_event if manager else None
                if not event or not ev.get('targetId') or ev['targetId'] != event.get('chest_id'):
                    continue
                # The interaction identifies the connection, not its character name.
                entry = next((c for c in clients if c.get('id') == cid), None)
                character = (entry or {}).get('guest') or {}
                if (not entry or admission.held(self, admission.character(entry))
                        or admission.service_blocked(self, admission.character(entry))
                        or entry.get('name', character.get('name')) != pname
                        or not character.get('id') or ev.get('actorId') != character['id']):
                    continue
                self.interactions_handled += 1
                manager.handle_chest_interact(self, entry, character.get('name'), role[len('event_chest_'):], now)
                continue
            target_id = int(ev.get('targetId') or 0)
            if role in ('ebon_board', 'ebon_ramp', 'galaxy_map', 'shuttle_term'):
                guest = self._ship_click(role, clients, ev)
                if not guest:
                    continue
                pname = guest['guest']['name']
            else:
                guest = self._find_guest_by_name(clients, pname)
                if guest is None:
                    continue
            if admission.held(self, admission.character(guest)) or admission.service_blocked(self, admission.character(guest)):
                continue
            self.interactions_handled += 1

            if self.flashpoint is not None and role.startswith('fp_'):
                with profile_refresh.action(self, pname, guest):
                    if self.flashpoint.handle_interact(guest, int(cid), pname, role, target_id):
                        continue

            if role in ('ebon_board', 'local_transit', 'shuttle_term'):
                if role == 'shuttle_term':
                    if self.zone.kind in ('flashpoint', 'raid'):
                        sinfo = self._click_ship_info(pname)
                        if not sinfo:
                            continue
                        hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                        hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                        row_lbl = (
                            f"1. Board {sinfo['owner'][:18]}'s {hull_short}"[:62]
                            if (sinfo['mode'] == 'party' and not sinfo['is_captain'])
                            else f'1. Board Your {hull_short} (Extract)'[:62]
                        )
                        hdr_lbl = 'RAID EXTRACTION' if self.zone.kind == 'raid' else 'FLASHPOINT EXTRACTION'
                        spec = {
                            'button': hull_short[:24],
                            'title': hdr_lbl,
                            'text': f'Active Operation: {self.zone.label}\n\nBoard the {hull_name} to extract from the operation:',
                            'rows': [
                                row_lbl,
                            ],
                            'back': 'Close',
                        }
                        callbacks = [
                            lambda g=guest, p=pname, cl=clients: self._board_ship(p, g, '', clients=cl),
                        ]
                        self.send_remote_menu(int(cid), spec, transit.ship_actions(self, guest, callbacks))
                        continue
                    role = 'ebon_board' if self.zone.zone_id in sandbox_mod.PLANET_SPACEPORT.values() else 'local_transit'

                local_zones = sandbox_mod.same_planet_zones(self.zone.zone_id)
                if role == 'ebon_board':
                    sinfo = self._click_ship_info(pname)
                    if not sinfo:
                        continue
                    hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                    hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                    if sinfo['mode'] == 'party' and not sinfo['is_captain']:
                        row_board = f"1. Board {sinfo['owner'][:16]}'s {hull_short}"[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Walk onto Party Leader {sinfo['owner']}'s {hull_name} to travel together:"
                        )
                    elif sinfo['mode'] == 'party':
                        row_board = f'1. Board Your {hull_short} (Party)'[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Board your {hull_name}. Party members walking aboard travel with you:"
                        )
                    else:
                        row_board = f'1. Board Your {hull_short} (Solo)'[:62]
                        board_desc = (
                            f"Docked Sector: {self.zone.label}\n"
                            f"Active Hull: {hull_name}\n\n"
                            f"Board your own private {hull_name} instance (or switch hulls in Hangar):"
                        )
                    rows = [row_board]
                    callbacks = [
                        lambda g=guest, p=pname, cl=clients: self._board_ship(p, g, '', clients=cl),
                    ]
                    for idx_z, sz in enumerate(local_zones[:3], 2):
                        rows.append(f'{idx_z}. Travel: {sz.label}'[:62])
                        callbacks.append(lambda g=guest, p=pname, z=sz.zone_id: self._travel_to_zone(p, z, guest_entry=g))
                    hangar_idx = len(rows) + 1
                    rows.append(f'{hangar_idx}. Starship Hangar & Hulls (>Ship)'[:62])
                    callbacks.append(lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_hangar_menu(self, c, p, g))
                    hull_key = sinfo.get('hull_key') or 'ship_ebon_hawk'
                    spec = {
                        'button': 'Starship Bay',
                        'title': 'EBON HAWK DOCKING BAY' if hull_key == 'ship_ebon_hawk' else 'STARSHIP DOCKING BAY',
                        'text': board_desc,
                        'rows': rows,
                        'back': 'Close',
                    }
                    self.send_remote_menu(int(cid), spec, transit.ship_actions(self, guest, callbacks))
                else:
                    if not local_zones:
                        sp_hint = sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet, 'manm26aa')
                        rows = [f'1. Return to Spaceport ({sp_hint})'[:62]]
                        callbacks = [lambda g=guest, p=pname, z=sp_hint: self._travel_to_zone(p, z, guest_entry=g)]
                    else:
                        rows = []
                        callbacks = []
                        for idx_z, sz in enumerate(local_zones[:5], 1):
                            rows.append(f'{idx_z}. Travel: {sz.label}'[:62])
                            callbacks.append(lambda g=guest, p=pname, z=sz.zone_id: self._travel_to_zone(p, z, guest_entry=g))
                    spec = {
                        'button': 'Local Transit',
                        'title': 'LOCAL PLANETARY TRANSIT',
                        'text': f'Current Sector: {self.zone.label}\n\nTravel locally on {self.zone.planet} (return to Spaceport for the Ebon Hawk):',
                        'rows': rows,
                        'back': 'Close',
                    }
                    self.send_remote_menu(int(cid), spec, callbacks)
            elif role == 'galaxy_map':
                self._open_galaxy_map_menu(int(cid), pname, guest, clients, page=1)
            elif role == 'ebon_ramp':
                sinfo = self._click_ship_info(pname)
                if not sinfo:
                    continue
                hull_name = sinfo.get('hull_name') or 'Ebon Hawk'
                hull_short = sinfo.get('hull_short') or 'Ebon Hawk'
                dest_id = sinfo['ship_planet']
                dest_spec = sandbox_mod.ZONE_BY_ID.get(dest_id)
                dest_lbl = (dest_spec.label if dest_spec else dest_id)[:40]
                if sinfo['mode'] == 'party' and sinfo['is_captain']:
                    aboard_n = sum(
                        1 for oc in clients
                        if not admission.held(self, admission.character(oc))
                        and not admission.service_blocked(self, admission.character(oc))
                        if self._ship_instance_for((oc.get('guest') or {}).get('name') or oc.get('name') or '')['phase_id'] == sinfo['phase_id']
                    )
                    row1 = f'1. Disembark Crew ({max(1, aboard_n)}): {dest_lbl}'[:62]
                    ramp_txt = (
                        f"Your {hull_name} — Plotted Course: {dest_lbl}\n\n"
                        f"Launch down the ramp to travel together with your Strike Party ({max(1, aboard_n)} aboard), or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                elif sinfo['mode'] == 'party':
                    row1 = f'1. Step Off Ramp Alone: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"{sinfo['owner']}'s {hull_name} — Plotted Course: {dest_lbl}\n\n"
                        f"Party Leader {sinfo['owner']} flies the ship cleanly for everyone aboard, or you may step off alone:"
                    )
                    row2 = "2. View Captain's Nav Console"
                elif sinfo['mode'] in ('visitor', 'guild', 'guest'):
                    row1 = f'1. Disembark From Ship: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"{sinfo['owner']}'s {hull_name} ({sinfo['mode'].title()}) — Plotted Course: {dest_lbl}\n\n"
                        f"Walk down the boarding ramp to disembark back to port:"
                    )
                    row2 = "2. View Captain's Nav Console"
                else:
                    row1 = f'1. Disembark Solo: {dest_lbl}'[:62]
                    ramp_txt = (
                        f"Your {hull_name} (Solo) — Plotted Course: {dest_lbl}\n\n"
                        f"Walk down the ramp to land solo at this destination, or re-chart the Galaxy Map:"
                    )
                    row2 = '2. Open Cockpit Galaxy Map'
                is_ebon_zone = self.zone.zone_id == sandbox_mod.EBON_HAWK_ZONE_ID
                row5_lbl = '5. Shuttle to Staged Flagship' if is_ebon_zone else '5. Shuttle to Ebon Hawk'
                row5_arg = '' if is_ebon_zone else 'ebon'
                spec = {
                    'button': 'Boarding Ramp',
                    'title': f"{hull_short.upper()} BOARDING RAMP"[:40],
                    'text': ramp_txt,
                    'rows': [
                        row1,
                        row2,
                        '3. Galactic War Map (>Conquest)',
                        '4. Starship Hangar & Hulls (>Ship)',
                        row5_lbl,
                    ],
                    'back': 'Close',
                }
                self.send_remote_menu(
                    int(cid),
                    spec,
                    transit.ship_actions(self, guest, [
                        lambda g=guest, p=pname, cl=clients: self._disembark_ebon_hawk_crew(
                            p, g, None, cl
                        ),
                        lambda c=int(cid), p=pname, g=guest, cl=clients: self._open_galaxy_map_menu(c, p, g, cl, page=1),
                        lambda c=int(cid), p=pname, g=guest: comlink_mod.open_conquest_map_menu(self, c, p, g, page=0),
                        lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_hangar_menu(self, c, p, g),
                        lambda p=pname, g=guest, sa=row5_arg, cl=clients: self._say_to_player(
                            p, g, fleet_mod.shuttle_to_ship(self, g, p, sa, clients=cl)[1]
                        ),
                    ]),
                )
            elif role == 'kolto_tank':
                tref = str(int(cid))
                gdata = (guest or {}).get('guest') or {}
                gid = int(gdata.get('id') or 0)
                pre_hp = int(gdata.get('hp') or 0)
                pre_maxhp = int(gdata.get('maxHp') or gdata.get('maxhp') or 0)
                if gid > 0:
                    try:
                        st = self._sandbox_op('npc_status', str(gid))
                        if isinstance(st, dict) and int(st.get('maxhp') or 0) > 0:
                            pre_hp = int(st.get('hp') or pre_hp)
                            pre_maxhp = int(st.get('maxhp') or pre_maxhp)
                    except RuntimeError:
                        pass
                rested_ok = True
                try:
                    rres = self._sandbox_op('rest', tref)
                    if isinstance(rres, dict) and rres.get('rested') is False:
                        rested_ok = False
                except RuntimeError:
                    rested_ok = False
                boons_on = bool(getattr(getattr(self, 'config', None), 'alignment_boons', False))
                service_label = 'medical service' if boons_on else 'medical or alignment service'
                rows = ['1. Requisition Medpac & Crystal (200 cr)']
                callbacks = [lambda p=pname, g=guest: self._buy_kolto_crystal(p, g)]
                if not boons_on:
                    rows.extend([
                        '2. Pledge Light Side (Safe Until PvP Toggled)',
                        '3. Embrace Dark Side (Safe Until PvP Toggled)',
                        '4. Stand Neutral (Defensive Only)',
                    ])
                    callbacks.extend([
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'light'),
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'dark'),
                        lambda p=pname, g=guest: self._handle_align_command(p, g, 'neutral'),
                    ])
                if rested_ok:
                    if gid > 0:
                        try:
                            self._sandbox_op('vfx', 1011, gid)
                        except RuntimeError:
                            pass
                    already_full = pre_maxhp > 0 and pre_hp >= pre_maxhp
                    healed_hp = max(0, pre_maxhp - pre_hp) if pre_maxhp > 0 else 0
                    if already_full:
                        chat_msg = (
                            f"[MED-STATION] {pname}: already at full health "
                            f"({pre_hp}/{pre_maxhp} HP) - Force & rested abilities refreshed."
                        )
                        menu_text = (
                            f"Kolto scan confirms full health ({pre_hp}/{pre_maxhp} HP) "
                            f"- Force & rested abilities refreshed.\n\nSelect a {service_label}:"
                        )
                    elif healed_hp > 0:
                        chat_msg = (
                            f"[MED-STATION] {pname}: Kolto bath restored +{healed_hp} HP "
                            f"({pre_maxhp}/{pre_maxhp} HP) & refreshed rested abilities."
                        )
                        menu_text = (
                            f"Your wounds are bathed in medicinal Kolto (+{healed_hp} HP to "
                            f"{pre_maxhp}/{pre_maxhp} HP & rested abilities restored).\n\n"
                            f"Select a {service_label}:"
                        )
                    else:
                        chat_msg = (
                            f"[MED-STATION] {pname}: Kolto bath complete - "
                            "HP & rested abilities refreshed."
                        )
                        menu_text = (
                            "Your wounds are bathed in medicinal Kolto "
                            f"(+100% HP & rested abilities restored).\n\nSelect a {service_label}:"
                        )
                else:
                    chat_msg = (
                        f"[MED-STATION] {pname}: active combat detected - "
                        "step clear of enemies for full Kolto restoration."
                    )
                    menu_text = (
                        "Kolto sensors detect active combat - full rest unavailable right now."
                        f"\n\nSelect a {service_label}:"
                    )
                self._say_to_player(pname, guest, chat_msg)
                spec = {
                    'button': 'Kolto Station',
                    'title': 'KOLTO BACTA STATION',
                    'text': menu_text,
                    'rows': rows,
                    'back': 'Close',
                }
                self.send_remote_menu(
                    int(cid),
                    spec,
                    callbacks,
                )
            elif role == 'ops_board':
                comlink_mod.open_main_comlink(self, int(cid), pname, guest)
            elif role == 'ship_vault':
                comlink_mod.open_bank_menu(self, int(cid), pname, guest)
            elif role == 'module_transition':
                target_mod = str(ev.get('tag') or '').strip().lower()
                entry_wp = str(ev.get('action') or '').strip().lower()
                if target_mod == sandbox_mod.EBON_HAWK_ZONE_ID or sandbox_mod.is_ship_zone(target_mod):
                    self._board_ship(pname, guest, '', clients=clients)
                elif target_mod in sandbox_mod.ZONE_BY_ID:
                    self._travel_to_zone(
                        pname,
                        target_mod,
                        guest_entry=guest,
                        entry_waypoint=entry_wp,
                    )
                else:
                    cd_key = (pname.lower(), target_mod)
                    if (now - float(self._sealed_transit_cd.get(cd_key, 0.0))) >= 10.0:
                        self._sealed_transit_cd[cd_key] = now
                        self._say(
                            f"[TRANSIT] {pname}: Sector '{target_mod}' is sealed — use the Rapid Transit Terminal or Ebon Hawk."
                        )
            elif role in ('quest_broker', 'job_board'):
                self._open_job_board_menu(int(cid), pname, guest)
            elif role.startswith('hqnpc_'):
                key_prefix = role[len('hqnpc_'):]
                tid_ev = int(ev.get('targetId') or 0)
                lrec = self.hub_legends.get(key_prefix) or next(
                    (
                        rec for k, rec in self.hub_legends.items()
                        if k[:24] == key_prefix or (tid_ev > 0 and int(rec.get('id') or 0) == tid_ev)
                    ),
                    None,
                )
                if lrec is not None:
                    self._talk_to_hq_npc(guest, lrec)
            elif role.startswith('vc_'):
                vendors_mod.open_consignment_vendor_menu(self, int(cid), pname, guest, vendor_id=f'hub_{role[3:]}')
            elif role.startswith('pv_'):
                vendors_mod.open_player_vendor_menu(self, int(cid), pname, guest, vendor_id=role[3:])
            elif role.startswith('craft_node_'):
                with profile_refresh.action(self, pname, guest):
                    craft_mod.handle_node_harvest(self, int(cid), pname, guest, role)
            elif role.startswith('craft_harv_'):
                craft_mod.open_harvester_menu(self, int(cid), pname, guest, role[len('craft_harv_'):])
            elif role == 'craft_bench':
                craft_mod.open_workbench_menu(self, int(cid), pname, guest)
            elif role.startswith('dq_corpse_'):
                qid = role[len('dq_corpse_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    was_done = bool(q.get('corpse_examined'))
                    q['corpse_examined'] = True
                    note = q.get('corpse_note') or q.get('forensics_body') or 'Precision vibroblade wound noted.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    if not was_done and isinstance(q.get('stages'), list):
                        dq_mod.advance_stage(q)
                    self._dirty_players.add(q_owner)
                    self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                    self._save_players()
                    self._say(f"[FORENSICS] {pname} examined {q.get('victim_name') or q.get('victim') or 'the victim'}: {note}")
            elif role.startswith('dq_clue_'):
                qid = role[len('dq_clue_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    was_done = bool(q.get('evidence_examined'))
                    q['evidence_examined'] = True
                    note = q.get('evidence_note') or q.get('forensics_clue') or 'Encrypted dock log matched.'
                    clues = list(q.get('clues_found') or [])
                    if note and note not in clues:
                        clues.append(note)
                    q['clues_found'] = clues
                    if not was_done and isinstance(q.get('stages'), list):
                        dq_mod.advance_stage(q)
                    self._dirty_players.add(q_owner)
                    self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                    self._save_players()
                    self._say(f"[EVIDENCE] {pname} decrypted datalog: {note}")
            elif role.startswith('dq_suspect_'):
                rest = role[len('dq_suspect_'):]
                qid, _, s_str = rest.rpartition('_')
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None and s_str.isdigit():
                    self._open_murder_suspect_menu(int(cid), q_owner, q_guest, q, int(s_str))
            elif role.startswith('dq_thief_'):
                qid = role[len('dq_thief_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._open_thief_confront_menu(int(cid), q_owner, q_guest, q, target_id)
            elif role.startswith('dq_drop_'):
                qid = role[len('dq_drop_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    st = dq_mod.current_stage(q) or {}
                    meta = st.get('meta') or {}
                    if st.get('kind') != 'loot_pickup' or meta.get('drop_claimed'):
                        self._say(f"{pname}: container already emptied.")
                        continue
                    drop_tpl = str(meta.get('drop_tpl') or q.get('required_item_tpl') or '').strip().lower()
                    drop_lbl = str(meta.get('drop_label') or q.get('required_item_label') or drop_tpl)
                    tref_o = str(int((q_guest or {}).get('id'))) if (isinstance(q_guest, dict) and q_guest.get('id') is not None) else q_owner
                    if drop_tpl and not is_unique_item(drop_tpl):
                        pickup = (q_owner, qid)
                        if pickup in attempted_drops:
                            continue
                        attempted_drops.add(pickup)
                        if not self._give_item_to_guest(tref_o, drop_tpl, expected_name=q_owner):
                            self._say(f"{q_owner}: could not confirm {drop_lbl}. Check your inventory before retrying.")
                            continue
                    meta['drop_claimed'] = True
                    try:
                        self._sandbox_op('remove_object', int(target_id))
                    except RuntimeError:
                        pass
                    self._say(f"[LOOTED] {q_owner} picked up {drop_lbl} ({drop_tpl}) into inventory.")
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Picked up {drop_lbl}.")
            elif role.startswith('dq_prop_'):
                qid = role[len('dq_prop_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    st = dq_mod.current_stage(q) or {}
                    if st.get('kind') == 'deliver_item':
                        self._handle_dynamic_quest_turnin(q_owner, q_guest, q)
                    else:
                        self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Examined {st.get('label') or 'objective'}.")
            elif role.startswith('dq_nexus_'):
                qid = role[len('dq_nexus_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._open_nexus_choice_menu(int(cid), q_owner, q_guest, q)
            elif role.startswith('dq_vip_') or role.startswith('dq_hostage_'):
                qid = role.split('_', 2)[-1]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._dispatch_quest_beat_voice(
                        q_owner, q_guest, q,
                        str(q.get('target_name') or 'Contact'),
                        'vip_or_hostage',
                        'escort_rally',
                        npc_id=target_id,
                    )
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Rallied {q.get('target_name') or 'contact'}.")
            elif role.startswith('dq_extract_'):
                qid = role[len('dq_extract_'):]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._say(f"[EXTRACTION] {q_owner} secured safe extraction at the shuttle beacon!")
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Reached extraction beacon.')
            elif role.startswith('dq_courier_') or role.startswith('dq_patron_'):
                qid = role.split('_', 2)[-1]
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    self._handle_dynamic_quest_turnin(q_owner, q_guest, q)
            elif role.startswith('dq_disp_'):
                rest = role[len('dq_disp_'):]
                qid, _, d_str = rest.rpartition('_')
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    inter = list(q.get('interviewed') or ())
                    d_idx = int(d_str) if d_str.isdigit() else 0
                    if d_idx not in inter:
                        inter.append(d_idx)
                        q['interviewed'] = inter
                        disps = q.get('disputants') or ('Delegate A', 'Delegate B')
                        d_name = disps[d_idx] if d_idx < len(disps) else f'Delegate #{d_idx + 1}'
                        self._dispatch_quest_beat_voice(
                            q_owner, q_guest, q,
                            d_name,
                            'faction_delegate',
                            'disputant_plea',
                            npc_id=target_id,
                            extra=dict(side_index=d_idx, disputants=list(disps)),
                        )
                        self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail=f"Heard statement from {d_name}.")
            elif role.startswith('dq_salvage_'):
                qid = role[len('dq_salvage_'):]
                sp_dq = self.dq_spawns.get(qid)
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    if isinstance(sp_dq, dict) and 'salvage_id' in sp_dq:
                        if not sp_dq.get('salvage_id') or (target_id and int(sp_dq.get('salvage_id') or 0) != int(target_id)):
                            self._say_to_player(pname, guest, f"{pname}: salvage node already searched.")
                            continue
                        sp_dq['salvage_id'] = 0
                    self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Inspected salvage container.')
            elif role.startswith('dq_node_'):
                rest = role[len('dq_node_'):]
                qid, _, _nidx = rest.rpartition('_')
                sp_dq = self.dq_spawns.get(qid)
                q_owner, q_guest, q = self._resolve_dq_click_target(pname, guest, qid, clients)
                if q is not None:
                    if isinstance(sp_dq, dict) and isinstance(sp_dq.get('node_ids'), list) and target_id > 0:
                        if int(target_id) not in sp_dq['node_ids']:
                            self._say_to_player(pname, guest, f"{pname}: relay node already disabled.")
                            continue
                        sp_dq['node_ids'].remove(int(target_id))
                    try:
                        self._sandbox_op('remove_object', int(target_id))
                    except RuntimeError:
                        pass
                    if isinstance(q.get('stages'), list):
                        changed, done_all = self._advance_dynamic_quest_stage(q_owner, q_guest, q, detail='Disabled hostile security relay.')
                        if not changed and not done_all:
                            st_c = dq_mod.current_stage(q) or {}
                            self._say(f"[SABOTAGE] {pname} disabled hostile relay ({st_c.get('progress', 0)}/{st_c.get('target_count', 2)}).")
                    else:
                        q['progress'] = int(q.get('progress') or 0) + 1
                        tgt = max(1, int(q.get('target_count') or 2))
                        if q['progress'] >= tgt:
                            self._complete_dynamic_quest(q_owner, q_guest, q, resolution='standard')
                        else:
                            self._dirty_players.add(q_owner)
                            self._sync_player_dynamic_journals(q_owner, guest_entry=q_guest, notify=True)
                            self._save_players()
                            self._say(f"[SABOTAGE] {pname} disabled hostile relay ({q['progress']}/{tgt}).")
            elif role == 'conquest_beacon':
                comlink_mod.open_conquest_beacon_menu(self, int(cid), pname, guest)
            elif role == 'holodeck_term':
                comlink_mod.open_holodeck_menu(self, int(cid), pname, guest, page=0)
            elif role == 'field_quartermaster':
                comlink_mod.open_field_quartermaster_menu(self, int(cid), pname, guest)
            elif role == 'rift_holo':
                self._handle_claim_command(pname, guest, now)
            elif role == 'arena_challenge':
                self._trigger_arena_challenge(pname, guest, now)
            elif role.startswith(('ship3_bay_', 'ship3_crew_')):
                sinfo = self._ship_instance_for(pname, refresh_owner=True)
                obj_meta = (getattr(self, '_ship3_object_phase', None) or {}).get(target_id)
                if obj_meta is not None and int(obj_meta.get('phase_id') or 0) != int((sinfo or {}).get('phase_id') or 0):
                    continue
                if role in ('ship3_bay_crafting_forge', 'ship3_crew_armorer'):
                    craft_mod.open_workbench_menu(self, int(cid), pname, guest)
                elif role in ('ship3_bay_medbay', 'ship3_crew_medic'):
                    tref = str(int(cid))
                    rested_ok = True
                    try:
                        rres = self._sandbox_op('rest', tref)
                        if isinstance(rres, dict) and rres.get('rested') is False:
                            rested_ok = False
                    except RuntimeError:
                        rested_ok = False
                    crate_cost, disc_note = fleet_mod.medpac_requisition_cost(self, pname, 200)
                    cost_lbl = f'{crate_cost}cr [{disc_note}]' if disc_note else f'{crate_cost}cr'
                    med_lines = [
                        'Medbay restored 100% HP & abilities.' if rested_ok else 'Medbay sensors detect active combat.',
                        f'Discounted Kolto supply: {cost_lbl}.',
                    ]
                    spec = settings_page._validate_spec({
                        'button': 'Ship Medbay',
                        'title': 'FLAGSHIP MEDBAY STATION',
                        'text': settings_page._wrap_desc(med_lines, width=44).replace('—', '-')[:1990],
                        'rows': [
                            f'1. Requisition Medpac & Crystal ({crate_cost}cr)'[:62],
                            '2. Crew Roster & Payroll Escrow',
                            '3. Homestead Deck Upgrade Bays',
                        ],
                        'back': 'Close',
                    })
                    self.send_remote_menu(
                        int(cid),
                        spec,
                        [
                            lambda p=pname, g=guest: self._buy_kolto_crystal(p, g),
                            lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_crew_menu(self, c, p, g, page=0),
                            lambda c=int(cid), p=pname, g=guest: comlink_mod.open_ship_upgrades_menu(self, c, p, g, page=0),
                        ],
                    )
                elif role == 'ship3_bay_cargo_vault':
                    comlink_mod.open_bank_menu(self, int(cid), pname, guest)
                elif role == 'ship3_bay_tactical_holodeck':
                    comlink_mod.open_holodeck_menu(self, int(cid), pname, guest, page=0)
                elif role == 'ship3_bay_engineering_bay':
                    comlink_mod.open_ship_upgrades_menu(self, int(cid), pname, guest, page=0)
                elif role == 'ship3_bay_trophy_hall':
                    comlink_mod.open_ship_trophy_menu(self, int(cid), pname, guest)
                elif role == 'ship3_crew_captain':
                    comlink_mod.open_ship_staging_menu(self, int(cid), pname, guest, page=0)
                elif role == 'ship3_crew_engineer':
                    comlink_mod.open_ship_crew_menu(self, int(cid), pname, guest, page=0)
                elif role == 'ship3_crew_quartermaster':
                    comlink_mod.open_ship_salvage_menu(self, int(cid), pname, guest)
            elif role.startswith('merc_') and hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                with profile_refresh.action(self, pname, guest):
                    self.merc_mgr.handle_interact(self, int(cid), pname, role, target_id)
            elif role == 'player' and target_id > 0:
                target_c = next(
                    (c for c in clients if int((c.get('guest') or {}).get('id') or 0) == target_id),
                    None,
                )
                if target_c is not None:
                    tname = (target_c.get('guest') or {}).get('name') or target_c.get('name') or 'Traveller'
                    spec = {
                        'button': 'Player Social',
                        'title': f'TRAVELLER: {tname[:24]}',
                        'text': f'Interact with fellow spacer {tname}.\nInvite to custom Strike Party or challenge to PvP.',
                        'rows': [
                            f'1. Invite {tname[:20]} to Party',
                            '2. Toggle PvP FFA Flag',
                            '3. Accept Pending Party Invite',
                            '4. Toggle Alignment PvP',
                        ],
                        'back': 'Close',
                    }
                    self.send_remote_menu(
                        int(cid),
                        spec,
                        [
                            lambda p=pname, g=guest, tn=tname, cl=clients: self._handle_party_command(p, g, f'invite {tn}', cl),
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'off' if self._ensure_player(p).get('pvp_ffa') else 'on', n),
                            lambda p=pname, g=guest, cl=clients: self._handle_party_command(p, g, 'accept', cl),
                            lambda p=pname, g=guest, n=now: self._handle_pvp_command(p, g, 'align', n),
                        ],
                    )

    def _claim_nearby_chest(self, guest_entry, now):
        g = guest_entry.get('guest') or {}
        gname = g.get('name') or guest_entry.get('name') or 'Traveller'
        cid = guest_entry.get('id')
        tref = str(int(cid)) if cid is not None else gname
        gpos = g.get('position') or [0.0, 0.0, 0.0]
        ready = []
        for ch_id, rec in self.container_timers.items():
            if not rec.get('has_loot'):
                continue
            cpos = rec.get('pos') or gpos
            d = math.dist(gpos[:2], cpos[:2]) if len(cpos) >= 2 else 0.0
            if d <= 18.0:
                ready.append((d, ch_id, rec))
        if not ready:
            self._say(f"{gname}, no stocked supply chest within 18m (wait for chest respawn).")
            return False
        ready.sort(key=lambda item: item[0])
        _, _chid, rec = ready[0]
        loot_table = K2_CHEST_LOOT_TABLE if (self.zone.game_id == 'k2' or self.config.galaxy_mode == 'k2') else CHEST_LOOT_TABLE
        tpl, label = self.rng.choice(loot_table)
        if is_unique_item(tpl):
            return False
        if self._give_item_to_guest(tref, tpl, expected_name=gname):
            rec['has_loot'] = False
            rec['next_refill_at'] = now + float(self.config.chest_respawn_sec)
            self._say(f"[CHEST] {gname} looted {label} ({tpl}) from {rec['tag']}.")
            return True
        return False
