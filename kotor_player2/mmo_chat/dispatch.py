"""Reading chat lines: chat channels between players, the replies the game's menu screens send, and speech
to nearby NPCs."""
from __future__ import annotations

import math
import time
from .. import dynamic_quests as dq_mod
from ..mmo_server import admission, profile_refresh


# The only `!` lines the server answers: chat channels between players, and the replies the game's own menu
# screens send. Any other `!word` is ordinary speech. Players are guided by the galaxy, not by commands
# (GUIDE-1, Ken 2026-12-10).
_CHAT_VERBS = frozenset({'!_menu', '!_startzone', '!g', '!gchat', '!w', '!tell', '!whisper', '!r', '!o', '!opschat'})
# Server-admin tools typed in game chat, answered only for config.admin_players. They stay until the RCON console
# offers them (sandbox_cluster.execute_rcon has no time or spawn command yet). Players never get them.
_ADMIN_VERBS = frozenset({'!settime', '!spawn'})


class ChatDispatchMixin:
    """Reading chat lines: chat channels between players, the replies the game's menu screens send, and speech to
    nearby NPCs."""

    def _is_admin_player(self, speaker: str) -> bool:
        who = str(speaker or '').strip().lower()
        if not who:
            return False
        admins = {
            str(a or '').strip().lower()
            for a in (getattr(getattr(self, 'config', None), 'admin_players', None) or ())
            if str(a or '').strip()
        }
        return who in admins

    def _process_chat_and_clicks(self, net, by_id=None, *, chat_lines=None, chat_events=None):
        by_id = by_id or {}
        clients = net.get('clients') or []
        clients_by_cid = {}
        for c in clients:
            if not isinstance(c, dict):
                continue
            try:
                if c.get('id') is not None:
                    clients_by_cid[int(c['id'])] = c
            except (TypeError, ValueError):
                pass

        for leg in net.get('legends') or ():
            if not isinstance(leg, dict):
                continue
            tag = str(leg.get('tag') or '')
            reqs = int(leg.get('talkRequests') or 0)
            if tag in self.hub_legends and reqs > self.hub_legends[tag]['talkRequests']:
                self.hub_legends[tag]['talkRequests'] = reqs
                guest = self._nearest_guest(clients, self.hub_legends[tag]['pos'])
                if not guest:
                    continue
                self._talk_to_hq_npc(guest, self.hub_legends[tag])

        parsed_entries = []
        if chat_events is not None:
            ev_list = list(chat_events)
            sig_list = [
                (
                    int(ev.get('sender') or 0),
                    str(ev.get('name') or ''),
                    str(ev.get('text') or ''),
                    round(float(ev.get('time') or 0.0), 3),
                )
                for ev in ev_list
                if isinstance(ev, dict)
            ]
            prev_ev = getattr(self, 'seen_chat_events_window', [])
            overlap_ev = 0
            for k in range(min(len(prev_ev), len(sig_list)), 0, -1):
                if list(prev_ev[-k:]) == list(sig_list[:k]):
                    overlap_ev = k
                    break
            new_ev = sig_list[overlap_ev:]
            self.seen_chat_events_window = sig_list
            if chat_lines is not None:
                self.seen_chat_window = list(chat_lines)
            for sender_id, _ev_name, ev_text, _ev_time in new_ev:
                if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                    continue
                guest = clients_by_cid.get(sender_id)
                if not guest:
                    continue
                speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                msg = ev_text.strip()
                if not speaker or ':' in speaker or not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))
        else:
            if chat_lines is None:
                try:
                    chat_lines = self.host.cmd('coopchat 100').get('output', [])
                except RuntimeError:
                    chat_lines = []
            else:
                chat_lines = list(chat_lines)
            prev = self.seen_chat_window
            overlap = 0
            for k in range(min(len(prev), len(chat_lines)), 0, -1):
                if list(prev[-k:]) == list(chat_lines[:k]):
                    overlap = k
                    break
            new_lines = list(chat_lines[overlap:])
            self.seen_chat_window = list(chat_lines)

            # Reject any spoofed colon prefixes in registered names and attribute longest valid client name first.
            valid_named_clients = []
            for c in clients:
                if not isinstance(c, dict):
                    continue
                cname = str((c.get('guest') or {}).get('name') or c.get('name') or '').strip()
                if not cname or ':' in cname or cname in ('Server', 'Combat'):
                    continue
                valid_named_clients.append((cname, c))
            valid_named_clients.sort(key=lambda pair: len(pair[0]), reverse=True)

            for line in new_lines:
                if isinstance(line, dict):
                    try:
                        sender_id = int(line.get('sender') or 0)
                    except (TypeError, ValueError):
                        continue
                    if sender_id <= 0 or sender_id == 0xFFFFFFFE:
                        continue
                    guest = clients_by_cid.get(sender_id)
                    if not guest:
                        continue
                    speaker = str((guest.get('guest') or {}).get('name') or guest.get('name') or '').strip()
                    msg = str(line.get('text') or '').strip()
                    if not speaker or ':' in speaker or not msg:
                        continue
                    parsed_entries.append((speaker, guest, msg))
                    continue
                if not isinstance(line, str) or ':' not in line:
                    continue
                matched_pair = None
                body = ''
                low_line = line.lower()
                for cname, cobj in valid_named_clients:
                    prefix = f'{cname.lower()}:'
                    if low_line.startswith(prefix):
                        matched_pair = (cname, cobj)
                        body = line[len(cname) + 1:]
                        break
                if matched_pair is None:
                    continue
                speaker, guest = matched_pair
                msg = body.strip()
                if not msg:
                    continue
                parsed_entries.append((speaker, guest, msg))

        now = time.monotonic()
        for speaker, guest, msg in parsed_entries:
            if admission.held(self, speaker) or admission.service_blocked(self, speaker):
                continue
            mlow = msg.lower()
            if mlow.startswith('/w '):
                msg = '!w ' + msg[3:]
            elif mlow.startswith('/whisper '):
                msg = '!w ' + msg[9:]
            elif mlow.startswith('/tell '):
                msg = '!w ' + msg[6:]
            elif mlow == '/r' or mlow.startswith('/r '):
                msg = '!r' + msg[2:]
            verb, _, arg_rest = msg.partition(' ')
            vlow = verb.lower()
            admin_tool = vlow in _ADMIN_VERBS and self._is_admin_player(speaker)
            if vlow not in _CHAT_VERBS and not admin_tool:
                partner = self._conversation_partner(speaker, guest, now)
                if partner is not None:
                    self._dispatch_grounded_npc_dialogue(guest, partner, msg)
                    continue
                low_msg = msg.lower()
                pool_npcs = list(self.hub_legends.values())
                if isinstance(self.quest_broker, dict):
                    pool_npcs.insert(0, self.quest_broker)
                addressed_npc = next(
                    (
                        nrec for nrec in pool_npcs
                        if str(nrec.get('name') or '').lower() in low_msg
                        or str(nrec.get('role') or '').lower() in ('leader', 'officer', 'secret', 'quartermaster', 'arbiter')
                        and f" {str(nrec.get('role') or '').lower()}" in f" {low_msg}"
                    ),
                    None,
                )
                is_dialogue_intent = (
                    dq_mod.looks_like_quest_inquiry(msg)
                    or addressed_npc is not None
                    or any(tok in low_msg for tok in (
                        'join ', 'induction', 'trial', 'mandalorian', 'jedi', 'sith', 'lore',
                        'chronicle', 'turn in', 'turnin', 'recovered', 'hello', 'greetings',
                        'who are you', 'tell me',
                    ))
                )
                if is_dialogue_intent and pool_npcs:
                    gpos = (guest.get('guest') or {}).get('position') or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                    cand = addressed_npc
                    best_d = 18.5
                    if cand is None:
                        for nrec in pool_npcs:
                            npos = nrec.get('pos')
                            d = math.dist(gpos[:2], npos[:2]) if (isinstance(npos, (list, tuple)) and len(npos) >= 2 and isinstance(gpos, (list, tuple)) and len(gpos) >= 2) else 5.0
                            if d <= best_d:
                                best_d = d
                                cand = nrec
                    if cand is not None:
                        self._dispatch_grounded_npc_dialogue(guest, cand, msg)
                continue
            self._active_guest_names.add(speaker)
            arg = arg_rest.strip()
            if admin_tool:
                if vlow == '!settime':
                    self._admin_set_world_time(speaker, arg, now)
                else:
                    self._admin_deploy_to_district(speaker, guest, arg)
                continue

            if vlow == '!_menu':
                tokens = arg.split()
                if not tokens:
                    continue
                tok0 = tokens[0].lower()
                cid_num = guest.get('id')
                menu_key = None
                if cid_num is not None and int(cid_num) in self._pending_menus:
                    menu_key = int(cid_num)
                elif speaker in self._pending_menus:
                    menu_key = speaker
                if menu_key is None:
                    continue
                actions = self._pending_menus.get(menu_key)
                if actions is None:
                    continue
                is_bound = hasattr(actions, 'player_name') and hasattr(actions, 'created_at')
                if is_bound:
                    # The native client sends a row index. A click already in this batch
                    # cannot have been made on a party menu we just opened.
                    if getattr(actions, 'menu_kind', '') == 'strike_party' and actions.created_at >= now:
                        continue
                    if actions.player_name and actions.player_name.lower() != speaker.lower():
                        # Bound to another player (e.g. stale reused cid) -> drop mismatching cid entry
                        if isinstance(menu_key, int):
                            removed = self._pending_menus.pop(menu_key, None)
                            if removed is not None:
                                self._invoke_menu_dismiss(removed)
                        continue
                    if actions.cid is not None and cid_num is not None and int(cid_num) != int(actions.cid):
                        continue
                    if actions.ttl > 0.0 and (now - actions.created_at) > actions.ttl:
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        self._say_private(speaker, guest, '[MENU] Menu expired — interact again.')
                        continue
                    if len(tokens) >= 2 and tokens[1] != actions.nonce:
                        continue
                    if tok0 in ('close', 'cancel', 'abort', '-1'):
                        self._pending_menus.pop(menu_key, None)
                        self._invoke_menu_dismiss(actions)
                        continue
                    if actions.origin_pos is not None and actions.max_dist and actions.max_dist > 0.0:
                        gpos = (guest.get('guest') or {}).get('position')
                        if isinstance(gpos, (list, tuple)) and len(gpos) >= 2:
                            dist = math.dist(gpos[:2], actions.origin_pos[:2])
                            if dist > actions.max_dist:
                                self._pending_menus.pop(menu_key, None)
                                self._invoke_menu_dismiss(actions)
                                self._say_private(speaker, guest, '[MENU] Moved too far away — menu closed.')
                                continue
                elif tok0 in ('close', 'cancel', 'abort', '-1'):
                    self._pending_menus.pop(menu_key, None)
                    continue

                try:
                    pick_idx = int(tokens[0])
                except ValueError:
                    continue
                self._pending_menus.pop(menu_key, None)
                if 0 <= pick_idx < len(actions):
                    fn = actions[pick_idx]
                    if callable(fn):
                        with profile_refresh.action(self, speaker, guest):
                            fn()
                continue

            if vlow == '!_startzone':
                if arg.lower() == 'choose':
                    prec = self._ensure_player(speaker)
                    if not prec.get('origin_chosen'):
                        cid_num = guest.get('id')
                        if cid_num is not None:
                            self._open_starting_world_menu(int(cid_num), speaker, guest, page=0)
                elif arg:
                    self._apply_starting_world(speaker, guest, arg, allow_already_chosen=False)
                continue
            elif vlow in ('!g', '!gchat'):
                ok, msg = self.guild_mgr.guild_chat(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow in ('!w', '!tell', '!whisper'):
                w_target, _, w_body = arg.partition(' ')
                ok, msg = self.whisper_mgr.whisper(self, speaker, guest, w_target, w_body, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow == '!r':
                ok, msg = self.whisper_mgr.reply(self, speaker, guest, arg, clients)
                if not ok:
                    self._say_private(speaker, guest, msg)
            elif vlow in ('!o', '!opschat'):
                ok_oc, msg_oc = self.ops_mgr.ops_chat(self, speaker, guest, arg, clients)
                if not ok_oc:
                    self._say_private(speaker, guest, msg_oc)

    def _admin_set_world_time(self, speaker, arg, now):
        """Admin tool: set the solar clock to an hour or a named time of day; with no hour, report it."""
        if arg:
            aliases = {'dawn': 6.0, 'day': 12.5, 'noon': 12.5, 'dusk': 18.25, 'sunset': 18.25, 'night': 0.5, 'midnight': 0.0}
            try:
                target_hr = aliases[arg.lower()] if arg.lower() in aliases else float(arg)
                hr = self.broadcast_world_clock(target_hr, enabled=True)
                self._say(f"[WORLD TIME] Solar clock set to {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}).")
            except ValueError:
                self._say(f"{speaker}: usage !settime <0..24 | dawn|day|dusk|night>")
        else:
            hr = self.current_world_hour(now)
            self._say(f"[WORLD TIME] {int(hr):02d}:{int((hr % 1) * 60):02d} ({self.world_phase_name(hr)}, cycle={int(self.config.day_night_cycle_sec)}s).")

    def _admin_deploy_to_district(self, speaker, guest, arg):
        """Admin tool: move the admin to one of this zone's districts."""
        req_d = arg.lower()
        if req_d not in self.districts:
            self._say(f"{speaker}: districts here are {', '.join(self.districts.keys())}.")
        else:
            cid = guest.get('id')
            tref = str(int(cid)) if cid is not None else speaker
            prec = self._ensure_player(speaker)
            prec['district'] = req_d
            self._dirty_players.add(speaker)
            self._move_guest(tref, self.districts[req_d])
            self._save_players()
            self._say(f"[SPAWN] {speaker} deployed to district {req_d}.")

    def _return_stuck_player_to_safety(self, speaker, guest, arg='', now=None):
        """Move a stuck player back to the hub plaza (or their district) at a safe spot.

        No world path reaches this yet (GUIDE-1 gap list)."""
        now = time.monotonic() if now is None else now
        cd_left = float(self._unstuck_cd.get(speaker, 0.0)) - now
        g = guest.get('guest') or {}
        if int(g.get('hp') or 0) <= 0 or speaker in self._downed_players:
            self._say(f"{speaker}: wait for Medbay evacuation first.")
        elif cd_left > 0.0:
            self._say(f"{speaker}: you can be moved again in {int(math.ceil(cd_left))}s.")
        else:
            prec = self._ensure_player(speaker)
            dname = (prec.get('district') or 'hub_plaza') if arg.lower() == 'local' else 'hub_plaza'
            dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
            cid = guest.get('id')
            tref = str(int(cid)) if cid is not None else speaker
            dpt = self._safe_point(dpt, clearance=0.75)
            self._move_guest(tref, dpt)
            prec['district'] = dname
            self._dirty_players.add(speaker)
            self._save_players()
            self._unstuck_cd[speaker] = now + 15.0
            self._say(f"[UNSTUCK] {speaker} returned cleanly to {dname}.")

    def _abandon_active_quests(self, speaker, guest):
        """Drop the player's active bounty, faction quest and unfinished contracts.

        No world path reaches this yet (GUIDE-1 gap list)."""
        prec = self._ensure_player(speaker)
        cleared = []
        if prec.get('active_quest') is not None:
            prec['active_quest'] = None
            cleared.append('bounty')
        if prec.get('active_faction_quest') is not None:
            prec['active_faction_quest'] = None
            cleared.append('faction quest')
        if speaker in self.trials:
            cleared.append('trial')
        if speaker in self.hidden_spawns:
            cleared.append('hidden quest')
        dq_list = list(prec.get('active_dynamic_quests') or [])
        incomplete_dq = [q for q in dq_list if not q.get('completed')]
        if incomplete_dq:
            for qd in incomplete_dq:
                self._despawn_dynamic_quest_props(str(qd.get('qid') or qd.get('id') or ''))
            prec['active_dynamic_quests'] = [q for q in dq_list if q.get('completed')]
            cleared.append('dynamic contracts')
        self._despawn_personal_champion(speaker)
        if cleared:
            self._dirty_players.add(speaker)
            self._save_players()
            self._say(f"[ABANDON] {speaker} abandoned {', '.join(cleared)}.")
        else:
            self._say(f"{speaker}: you have no active quest or trial to abandon.")

    def _rest_in_safe_zone(self, speaker, guest, now=None):
        """Restore a player to full health in a safe zone and give them a medpac.

        No world path reaches this yet (GUIDE-1 gap list)."""
        now = time.monotonic() if now is None else now
        hub_pt = self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
        gpos = (guest.get('guest') or {}).get('position') or hub_pt
        cd_left = float(self._rest_cd.get(speaker, 0.0)) - now
        near_hostile = False
        for camp in self.camps:
            if camp.get('mobs') and math.dist(gpos[:2], camp['anchor'][:2]) <= 18.0:
                near_hostile = True
                break
        if self.boss and self.boss.get('id') and math.dist(gpos[:2], self.boss['anchor'][:2]) <= 22.0:
            near_hostile = True
        if not self._zone_is_safe():
            self._say(f"{speaker}: you can only rest inside a city hub or safe zone.")
        elif near_hostile:
            self._say(f"{speaker}: you can't rest with enemies nearby!")
        elif cd_left > 0.0:
            self._say(f"{speaker}: you can rest again in {int(math.ceil(cd_left))}s.")
        else:
            cid = guest.get('id')
            tref = str(int(cid)) if cid is not None else speaker
            try:
                res = self._sandbox_op('rest', tref)
                if isinstance(res, dict) and res.get('rested') is False:
                    self._say(f"{speaker}: you can't rest while in combat or with enemies nearby!")
                    return
                self._give_item_to_guest(tref, 'g_i_medeqpmnt01')
                self._rest_cd[speaker] = now + 30.0
                self._say(f"[REST] {speaker} recovered full vitality at hub_plaza and packed a spare Medpac.")
            except RuntimeError:
                self._say(f"{speaker}: unable to rest right now.")
