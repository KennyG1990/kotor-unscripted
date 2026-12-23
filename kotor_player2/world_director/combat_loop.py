"""The live combat and spawn loop, and what happens when a mob dies."""
from __future__ import annotations

import math
from .. import conquest as conquest_mod
from .. import dynamic_quests as dq_mod
from .. import factions as factions_mod
from .. import mmo_crafting as craft_mod
from .. import mmo_raids as raids_mod
from ..mmo_server import admission, item_receipt
from .. import world_news as news_mod

from .catalog import MOB_LOOT_TABLE
from .loot import is_unique_item
from . import boss_gear_checks as boss_gear_checks_mod
from . import boss_legendary as boss_legendary_mod


class CombatLoopMixin:
    """The live combat and spawn loop, and what happens when a mob dies."""

    def _on_mob_killed(self, camp, mob_info, nearby_guests, all_clients):
        base_recipients = list(nearby_guests or all_clients)
        by_name = {
            ((c.get('guest') or {}).get('name') or c.get('name')): c
            for c in (all_clients or ())
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }
        recipients = list(base_recipients)
        seen_names = {((c.get('guest') or {}).get('name') or c.get('name')) for c in recipients}
        for c in base_recipients:
            cname = (c.get('guest') or {}).get('name') or c.get('name')
            cpos = (c.get('guest') or {}).get('position')
            party = self._party_of(cname)
            if not party:
                continue
            for mname in party.get('members', ()):
                if mname in seen_names or mname not in by_name:
                    continue
                mc = by_name[mname]
                mpos = (mc.get('guest') or {}).get('position')
                if cpos and mpos and math.dist(cpos[:2], mpos[:2]) > 45.0:
                    continue
                recipients.append(mc)
                seen_names.add(mname)
        recipients = [c for c in recipients if not admission.paused(self, admission.character(c))]
        if not recipients:
            return
        for c in recipients:
            cid = c.get('id')
            gname = (c.get('guest') or {}).get('name') or c.get('name')
            party = self._party_of(gname)
            synergy = 1.0
            if party:
                present = sum(1 for m in party.get('members', ()) if m in seen_names)
                if present >= 2:
                    synergy = min(1.36, 1.0 + 0.12 * (present - 1))
            self._grant_xp_and_credits(c, int(round(mob_info['xp'] * synergy)), int(round(mob_info['credits'] * synergy)))
            tref = str(int(cid)) if cid is not None else gname
            prec = self._ensure_player(gname)
            bonuses = factions_mod.passive_bonuses_for_player(prec)
            q = prec.get('active_quest')
            if q and q.get('kills', 0) < q.get('target', 3):
                q['kills'] += 1
            fq = prec.get('active_faction_quest')
            if isinstance(fq, dict) and not fq.get('is_hidden') and int(fq.get('progress', 0)) < int(fq.get('target', 3)):
                fq['progress'] = int(fq.get('progress', 0)) + 1
            for dq in list(prec.get('active_dynamic_quests') or ()):
                if not isinstance(dq, dict) or dq.get('completed'):
                    continue
                if dq.get('archetype') == 'cull_hunt' and str(dq.get('target_zone') or self.zone.zone_id).lower() == self.zone.zone_id:
                    st_dq = dq_mod.current_stage(dq)
                    if isinstance(dq.get('stages'), list):
                        if st_dq and st_dq.get('kind') == 'defeat_or_confront':
                            self._advance_dynamic_quest_stage(gname, c, dq, detail='Culled hostile camp target.')
                    else:
                        dq['progress'] = int(dq.get('progress') or 0) + 1
                        tgt_c = max(1, int(dq.get('target_count') or 4))
                        self._dirty_players.add(gname)
                        if dq['progress'] >= tgt_c:
                            self._complete_dynamic_quest(gname, c, dq, resolution='standard')
                        else:
                            self._sync_player_dynamic_journals(gname, guest_entry=c, notify=False)
            first_drop = int(prec.get('drops_received') or 0) == 0
            loot_mult = max(0.25, float(getattr(self.config, 'loot_drop_multiplier', 1.0) or 1.0))
            eff_rate = (0.55 + float(bonuses['drop_bonus'])) * loot_mult
            whole_drops = int(eff_rate)
            drop_count = whole_drops + (1 if self.rng.random() < (eff_rate - whole_drops) else 0)
            if first_drop and drop_count < 1:
                drop_count = 1
            drop_count = min(3, drop_count)
            for _ in range(drop_count):
                tpl, label = self.rng.choice(MOB_LOOT_TABLE)
                if not is_unique_item(tpl) and self._give_item_to_guest(tref, tpl, expected_name=gname):
                    prec['drops_received'] = int(prec.get('drops_received') or 0) + 1
                    self.mob_drops_granted += 1
                    self._say(f"[LOOT] {gname} recovered {label} from {camp['name']}!")
        self._save_combat_rewards(recipients)
        self._leads_on_kill(camp, recipients)
        if hasattr(self, 'conquest_mgr') and conquest_mod.is_contestable_zone(
            self.zone.zone_id, getattr(self.config, 'galaxy_mode', 'k1')
        )[0]:
            for c in recipients:
                cname = (c.get('guest') or {}).get('name') or c.get('name')
                if not cname:
                    continue
                cprec = self._ensure_player(cname)
                cfid = conquest_mod.player_primary_faction(cprec)
                if cfid:
                    cres = self.conquest_mgr.award_war_kill_pressure(self.zone.zone_id, cname, cfid)
                    if cres.get('flipped'):
                        self.broadcast_world_event(cres['message'])
                    break

    def _tick_bloodied_traits(self, by_id):
        tracked = getattr(self, '_bloodied_tracked', None)
        if not tracked or not by_id:
            return
        for cid, entry in list(tracked.items()):
            obj = by_id.get(cid)
            if obj is None:
                misses = int(entry.get('missing_polls', 0)) + 1
                entry['missing_polls'] = misses
                if misses < 30:
                    continue
                try:
                    obj = self._sandbox_op('npc_status', int(cid))
                except RuntimeError:
                    tracked.pop(cid, None)
                    continue
                if not isinstance(obj, dict) or obj.get('dead') or (obj.get('hp') is not None and int(obj.get('hp')) <= 0):
                    tracked.pop(cid, None)
                    continue
            entry['missing_polls'] = 0
            if obj.get('dead') or (obj.get('hp') is not None and int(obj.get('hp')) <= 0):
                tracked.pop(cid, None)
                continue
            if entry.get('bloodied'):
                continue
            hp = obj.get('hp')
            maxhp = obj.get('maxhp')
            if hp is not None and maxhp is not None and int(maxhp) > 0 and int(hp) * 2 < int(maxhp):
                halved = max(0.25, round(float(entry.get('base_dmg_mult', 1.0)) * 0.5, 3))
                try:
                    self._sandbox_op('tune_npc', int(cid), '-', '-', '-', '-', '-', '-', f'{halved:.3f}')
                except RuntimeError:
                    continue
                entry['bloodied'] = True

    def _update_combat_and_spawns(self, net, dump, now, *, guest_actions=None):
        by_id = {x.get('id'): x for x in (dump.get('nearby') or []) if isinstance(x, dict) and x.get('id')}
        clients = net.get('clients') or []
        self._sync_guest_party_and_pvp(clients, now)
        self._poll_hostile_combat_barks(by_id, clients, now)
        self._tick_bloodied_traits(by_id)
        living_guests = [
            c for c in clients
            if (c.get('guest') or {}).get('hp', 0) > 0
            and not (by_id.get((c.get('guest') or {}).get('id')) or {}).get('dead')
        ]

        hub_pt = self.districts.get('hub_plaza')
        if hub_pt and self._zone_is_safe():
            managed_ids = {m for camp in self.camps for m in camp['mobs']}
            for pat in self.patrols:
                if pat.get('mob_id'):
                    managed_ids.add(pat['mob_id'])
            if self.boss and self.boss.get('id'):
                managed_ids.add(self.boss['id'])
            if self.boss and self.boss.get('ward_guards'):
                managed_ids.update(self.boss['ward_guards'])
            ac_state = getattr(self, 'arena_challenge', None)
            if isinstance(ac_state, dict):
                if ac_state.get('id'):
                    managed_ids.add(int(ac_state['id']))
                managed_ids.update(int(aid) for aid in (ac_state.get('add_ids') or ()) if aid)
            if self.relic_rift and self.relic_rift.get('guards'):
                managed_ids.update(self.relic_rift['guards'].keys())
            for tr in self.trials.values():
                if tr.get('champion_id'):
                    managed_ids.add(tr['champion_id'])
            for hs in self.hidden_spawns.values():
                if hs.get('champion_id'):
                    managed_ids.add(hs['champion_id'])
            for sp in self.dq_spawns.values():
                for sk in ('champion_id', 'thief_id', 'vip_id', 'hostage_id', 'patron_id'):
                    if sp.get(sk):
                        managed_ids.add(int(sp[sk]))
                for arr_sk in ('suspect_ids', 'disputant_ids'):
                    for sid_v in (sp.get(arr_sk) or ()):
                        if sid_v:
                            managed_ids.add(int(sid_v))
            if self.zone_consignment_vendor and self.zone_consignment_vendor.get('id'):
                managed_ids.add(int(self.zone_consignment_vendor['id']))
            for pv in (self.zone_player_vendors or {}).values():
                if isinstance(pv, dict) and pv.get('id'):
                    managed_ids.add(int(pv['id']))
            if getattr(self, 'zone_conquest_beacon', None) and self.zone_conquest_beacon.get('id'):
                managed_ids.add(int(self.zone_conquest_beacon['id']))
            gar = getattr(self, 'zone_garrison', None) or {}
            managed_ids.update(int(pid) for pid in (gar.get('patrol_ids') or ()) if pid)
            gqm = gar.get('quartermaster')
            if isinstance(gqm, dict) and gqm.get('id'):
                managed_ids.add(int(gqm['id']))
            if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                managed_ids.update(int(mid) for mid in self.merc_mgr.active_mercs.keys())
            ev_active = getattr(getattr(self, 'event_mgr', None), 'active_event', None)
            if isinstance(ev_active, dict):
                managed_ids.update(int(mid) for mid in (ev_active.get('mob_ids') or ()) if mid)
            if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None:
                managed_ids.update(self.holodeck_mgr.active_mob_ids())
            if hasattr(self, '_ship3_managed_ids'):
                managed_ids.update(self._ship3_managed_ids())
            managed_ids.update(x for x in (self.leader_id, self.player_id) if x)
            pacify_radius = 65.0 if self.zone.kind in ('hq', 'sanctuary') else 24.0
            for cid_raw, obj in by_id.items():
                if (obj.get('type') == 'creature' and not obj.get('dead')
                        and cid_raw not in managed_ids
                        and (obj.get('hostile') or obj.get('faction') == 1)):
                    opos = obj.get('pos')
                    if isinstance(opos, (list, tuple)) and len(opos) >= 2 and math.hypot(float(opos[0]) - hub_pt[0], float(opos[1]) - hub_pt[1]) <= pacify_radius:
                        try:
                            self._sandbox_op('set_faction', int(cid_raw), 5)
                        except RuntimeError:
                            pass

        living_by_name = {
            ((c.get('guest') or {}).get('name') or c.get('name')): (c.get('guest') or {})
            for c in living_guests
            if ((c.get('guest') or {}).get('name') or c.get('name'))
        }

        def _has_nearby_living_party_ally(player_name: str, player_pos) -> bool:
            ops_mgr = getattr(self, 'ops_mgr', None)
            members = ()
            if ops_mgr is not None:
                ops = ops_mgr.ops_of(player_name)
                if ops is not None:
                    members = ops_mgr.members_of(ops)
            if not members:
                party = self._party_of(player_name)
                if party and party.get('members'):
                    members = party['members']
            for m in members:
                if not m or m == player_name or m not in living_by_name:
                    continue
                ally_g = living_by_name[m]
                apos = ally_g.get('position')
                if isinstance(player_pos, (list, tuple)) and len(player_pos) >= 2 and isinstance(apos, (list, tuple)) and len(apos) >= 2:
                    if math.dist(player_pos[:2], apos[:2]) <= 30.0:
                        return True
                else:
                    return True
            return False

        # Individual Medbay Evacuation: fallen guests respawn solo at their chosen district after 3s
        # (15s field-revive window when a living Party/Ops ally is nearby <=30m, paused while being revived).
        for c in clients:
            g = c.get('guest') or {}
            gid = g.get('id')
            cid = c.get('id')
            gname = g.get('name') or c.get('name')
            if not gid or not gname:
                continue
            prec = self._ensure_player(gname)
            prec.pop('downed_at', None)
            obj = by_id.get(gid)
            if hasattr(self, 'holodeck_mgr') and self.holodeck_mgr is not None and self.holodeck_mgr.is_participant(gname):
                g_dead = bool((obj and obj.get('dead')) or int(g.get('hp') or 0) <= 0)
                if g_dead or int(g.get('hp') or 0) <= 1:
                    self.holodeck_mgr.handle_participant_ko(self, gname, g, obj, now)
                continue
            self._record_guest_damage(gname, gid, g, obj, by_id, clients, now)
            is_dead = bool((obj and obj.get('dead')) or int(g.get('hp') or 0) <= 0)
            vpos = g.get('position') or (obj.get('pos') if isinstance(obj, dict) else None) or [0.0, 0.0, 0.0]
            drec = self._downed_players.get(gname)
            if is_dead and drec is None:
                evac_delay = 15.0 if _has_nearby_living_party_ally(gname, vpos) else 3.0
                drec = dict(at=now, gid=int(gid), paused_sec=0.0, last_ts=now, evac_delay=evac_delay)
                self._downed_players[gname] = drec
                craft_mod.apply_death_wear(self, gname, cid, delta=-10)
                if not self._is_in_sanctuary(gname, vpos, now):
                    vparty = self._party_of(gname)
                    valign = int(prec.get('alignment', 50))
                    vband = self._alignment_band(valign)
                    best_k, best_score, best_reason = None, (99, 24.01), 'pve'
                    for kc in living_guests:
                        kg = kc.get('guest') or {}
                        kname = kg.get('name') or kc.get('name')
                        if not kname or kname == gname:
                            continue
                        kparty = self._party_of(kname)
                        if vparty is not None and kparty is not None and vparty['id'] == kparty['id']:
                            continue
                        kpos = kg.get('position')
                        if not kpos or self._is_in_sanctuary(kname, kpos, now):
                            continue
                        kd = math.dist(vpos[:2], kpos[:2])
                        if kd > 24.0:
                            continue
                        kprec = self._ensure_player(kname)
                        kobj = by_id.get(kg.get('id')) or {}
                        ktarget = (kobj.get('attackTarget') == gid or kobj.get('target') == gid)
                        pvp_hostile, reason = self._is_pvp_pair_hostile(
                            prec,
                            kprec,
                            same_party=False,
                            in_sanctuary=False,
                            contestant_a=(self._is_beacon_contestant(gname, now) if hasattr(self, '_is_beacon_contestant') else False),
                            contestant_b=(self._is_beacon_contestant(kname, now) if hasattr(self, '_is_beacon_contestant') else False),
                        )
                        if pvp_hostile:
                            score = (0 if ktarget else 1, kd)
                            if score < best_score:
                                best_k, best_score = kc, score
                                best_reason = reason
                    if best_k is not None:
                        kg = best_k.get('guest') or {}
                        kname = kg.get('name') or best_k.get('name')
                        kprec = self._ensure_player(kname, mark_dirty=True)
                        kprec['pvp_kills'] = int(kprec.get('pvp_kills') or 0) + 1
                        prec['pvp_deaths'] = int(prec.get('pvp_deaths') or 0) + 1
                        self._dirty_players.add(gname)
                        kband = self._alignment_band(int(kprec.get('alignment', 50)))
                        vbounty = int(prec.get('bounty_credits') or 0)
                        if vbounty > 0:
                            prec['bounty_credits'] = 0
                            self._grant_xp_and_credits(best_k, 300, vbounty)
                            self._say(f"[BOUNTY CLAIMED] {kname} defeated outlaw {gname} and collected {vbounty} cr!")
                        else:
                            self._grant_xp_and_credits(best_k, 250, 75)
                            if best_reason in ('order_war', 'force_war'):
                                self._say(f"[FORCE WAR PVP] {kname} ({kband}) vanquished {gname} ({vband}) (+250 XP, +75 cr)!")
                            else:
                                kprec['bounty_credits'] = int(kprec.get('bounty_credits') or 0) + 150
                                self._say(f"[PVP KILL] {kname} struck down {gname}! Outlaw bounty on {kname}: {kprec['bounty_credits']} cr.")
                        self._save_players()
                        kfid = conquest_mod.player_primary_faction(kprec)
                        vfid = conquest_mod.player_primary_faction(prec)
                        if kfid and kfid == vfid:
                            cres_strike = factions_mod.record_censure_strike(kprec, kfid, 'allied_pvp_betrayal')
                            self._dirty_players.add(kname)
                            self._save_players()
                            self._say(
                                f"[CENSURE] {kname} attacked allied {conquest_mod.faction_short_name(kfid)} member {gname} "
                                f"(Strike {cres_strike['strikes']}/3 - {cres_strike['status'].upper()})!"
                            )
                        if hasattr(self, 'conquest_mgr') and conquest_mod.is_contestable_zone(
                            self.zone.zone_id, getattr(self.config, 'galaxy_mode', 'k1')
                        )[0]:
                            if kfid and kfid != vfid:
                                cres = self.conquest_mgr.award_war_kill_pressure(
                                    self.zone.zone_id,
                                    kname,
                                    kfid,
                                    base_pressure=conquest_mod.WAR_KILL_BASE_PRESSURE * 2.0,
                                )
                                if cres.get('flipped'):
                                    conquest_mod.sync_zone_conquest_garrison(self, force_respawn=True)
                                    self.broadcast_world_event(cres['message'])
                        continue
                hit = self._last_combat_hit.get(gname)
                delay_s = int(evac_delay)
                if hit and (now - float(hit['at'])) <= 15.0:
                    recap = f"{hit['attacker']} (-{hit['dmg']} HP) in {hit['zone']}"
                    prec['last_death_recap'] = recap
                    self._dirty_players.add(gname)
                    self._save_players()
                    self._say(f"[DEATH RECAP] {gname} was defeated by {recap} — medical evac in {delay_s}s...")
                else:
                    self._say(f"[DOWNED] {gname} fell in combat — medical evac in {delay_s}s...")
            elif not is_dead and drec is not None:
                # Keep countdown active if C++ hostUpdateGuests respawns a decayed corpse at 1 HP in-place
                respawned_in_place = (int(gid) != int(drec['gid'])) or (int(g.get('hp') or 0) <= 1)
                if not respawned_in_place:
                    self._downed_players.pop(gname, None)
                    continue
            drec = self._downed_players.get(gname)
            if drec is None:
                continue
            being_revived = bool(g.get('beingRevived'))
            dt_tick = max(0.0, now - float(drec.get('last_ts', now)))
            drec['last_ts'] = now
            if being_revived:
                drec['paused_sec'] = float(drec.get('paused_sec', 0.0)) + dt_tick
                continue
            evac_delay = 15.0 if _has_nearby_living_party_ally(gname, vpos) else 3.0
            drec['evac_delay'] = evac_delay
            elapsed_active = (now - float(drec['at'])) - float(drec.get('paused_sec', 0.0))
            if elapsed_active >= evac_delay:
                self._downed_players.pop(gname, None)
                dname = prec.get('district') or 'hub_plaza'
                dpt = self.districts.get(dname) or self.districts.get('hub_plaza') or (0.0, 0.0, 0.0)
                tref = str(int(cid)) if cid is not None else gname
                try:
                    self._sandbox_op(
                        'revive', tref,
                        f'{float(dpt[0]):.2f}', f'{float(dpt[1]):.2f}', f'{float(dpt[2]):.2f}', 100,
                    )
                    self._medbay_grace_until[gname] = now + 15.0
                    fee_note = ''
                    pen_pct = max(0, min(50, int(getattr(self.config, 'death_credit_penalty_pct', 0) or 0)))
                    if pen_pct > 0:
                        try:
                            inv_res = self._sandbox_op('inventory', tref)
                            cur_cr = max(0, int((inv_res or {}).get('credits') or 0))
                            fee = int(round(cur_cr * pen_pct / 100.0))
                            if fee > 0:
                                self._sandbox_op('grant', tref, 0, -fee, '-')
                                fee_note = f' (-{fee} cr medical fee)'
                        except RuntimeError:
                            pass
                    try:
                        self._sandbox_op('pvp', 'sanctuary', tref, 1)
                        self._sandbox_op('pvp', 'grace', tref, 15)
                        self._sandbox_op('pvp', 'peace', tref)
                        self._synced_sanctuary[gname] = True
                    except RuntimeError:
                        pass
                    self._say(f"[MEDBAY] {gname} evacuated and revived at {dname} (15s sanctuary grace){fee_note}.")
                except RuntimeError:
                    pass

        # 1. Monitor camps (per-slot periodic respawns + 8m anti-spawn-camp deferral)
        for camp in self.camps:
            dead_ids = []
            for mid, minfo in camp['mobs'].items():
                obj = by_id.get(mid)
                if obj is None or obj.get('dead'):
                    dead_ids.append(mid)
            for mid in dead_ids:
                minfo = camp['mobs'].pop(mid)
                slot_pos = camp['anchor']
                for slot in camp.get('slots') or ():
                    if slot.get('mob_id') == mid:
                        slot['mob_id'] = None
                        slot['respawn_at'] = now + float(self.config.camp_respawn_sec)
                        slot['defer_count'] = 0
                        slot_pos = slot['pos']
                        break
                near = [
                    c for c in living_guests
                    if math.dist(((c.get('guest') or {}).get('position') or slot_pos)[:2], slot_pos[:2]) <= 45.0
                ]
                self._on_mob_killed(camp, minfo, near, living_guests)
                if getattr(self, 'society_sim', None) is not None:
                    death_pos = (by_id.get(mid) or {}).get('pos') or slot_pos
                    try:
                        self.society_sim.on_mob_killed(self, mid, pos=death_pos, now=now)
                    except Exception as err:
                        if hasattr(self, '_log_admin'):
                            self._log_admin(f'[SOCIETY-SIM] Kill hook error ignored: {err}')
                if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None:
                    for nc in (near or living_guests):
                        nname = (nc.get('guest') or {}).get('name') or nc.get('name')
                        if nname:
                            self.bounty_mgr.record_progress(self, nname, 'cull', 1)
                if not camp['mobs']:
                    camp['respawn_at'] = now + float(self.config.camp_respawn_sec)
        self._respawn_due_camps(now, living_guests=living_guests)

        # 1b. Monitor periodic wandering patrols
        for pat in self.patrols:
            pmid = pat.get('mob_id')
            if pmid is None:
                continue
            obj = by_id.get(pmid)
            if obj is None or obj.get('dead'):
                pat['mob_id'] = None
                pat['respawn_at'] = now + float(self.config.patrol_respawn_sec)
                pat['defer_count'] = 0
                wps = pat.get('waypoints') or ((0.0, 0.0, 0.0),)
                ref_pos = (obj.get('pos') if isinstance(obj, dict) and obj.get('pos') else wps[pat['wp_idx'] % len(wps)])
                near = [
                    c for c in living_guests
                    if math.dist(((c.get('guest') or {}).get('position') or ref_pos)[:2], ref_pos[:2]) <= 45.0
                ]
                self._on_mob_killed(
                    dict(name=pat['name']),
                    dict(xp=pat['xp'], credits=pat['credits']),
                    near,
                    living_guests,
                )
                if getattr(self, 'society_sim', None) is not None:
                    try:
                        self.society_sim.on_mob_killed(self, pmid, pos=ref_pos, now=now)
                    except Exception as err:
                        if hasattr(self, '_log_admin'):
                            self._log_admin(f'[SOCIETY-SIM] Kill hook error ignored: {err}')
        self._respawn_due_patrols(now, living_guests=living_guests)
        self._tick_patrols(now, by_id)
        self._maintain_ambient_and_hq_npcs(now, by_id)
        self._tick_hub_guides(now, clients)
        self._tick_leads(now, clients)
        self._tick_world_cues(now, clients)
        self._poll_force_combos(living_guests, by_id, now, guest_actions=guest_actions)
        self._tick_relic_rift(now, clients, by_id)
        tick_arena = getattr(self, '_tick_arena_challenge', None)
        if callable(tick_arena):
            tick_arena(now, by_id, clients, living_guests)
        if self.flashpoint is not None:
            self.flashpoint.tick(by_id, clients, now)

        # 2. Monitor personal Jedi/Sith Trial champions & Hidden Quest champions (+ orphan/timeout cleanup)
        connected_names = {
            str((c.get('guest') or {}).get('name') or c.get('name') or '')
            for c in clients
        }
        for gname in list(self.trials):
            tr = self.trials[gname]
            obj = by_id.get(tr['champion_id'])
            if obj is None or obj.get('dead'):
                if admission.paused(self, gname):
                    continue
                del self.trials[gname]
                guest = self._find_guest_by_name(clients, gname)
                if guest:
                    self._complete_trial(guest, tr)
                continue
            if gname in connected_names:
                tr['missing_since'] = None
            else:
                if tr.get('missing_since') is None:
                    tr['missing_since'] = now
                if now - float(tr['missing_since']) >= 15.0:
                    self._despawn_personal_champion(gname)
                    continue
            if tr.get('spawned_at') and now - float(tr['spawned_at']) >= 300.0:
                self._despawn_personal_champion(gname)

        for gname in list(self.hidden_spawns):
            hs = self.hidden_spawns[gname]
            obj = by_id.get(hs['champion_id'])
            if obj is None or obj.get('dead'):
                del self.hidden_spawns[gname]
                guest = self._find_guest_by_name(clients, gname)
                if guest:
                    self._complete_hidden_quest(guest, hs)
                continue
            stale = False
            if gname in connected_names:
                hs['missing_since'] = None
            else:
                if hs.get('missing_since') is None:
                    hs['missing_since'] = now
                if now - float(hs['missing_since']) >= 15.0:
                    stale = True
            if hs.get('spawned_at') and now - float(hs['spawned_at']) >= 300.0:
                stale = True
            if stale:
                self._despawn_personal_champion(gname)
                prec_h = self.players.get(gname)
                if isinstance(prec_h, dict):
                    fq_h = prec_h.get('active_faction_quest')
                    if isinstance(fq_h, dict) and fq_h.get('is_hidden'):
                        prec_h['active_faction_quest'] = None
                        self._dirty_players.add(gname)
                        self._save_players()

        for qid, sp in list(self.dq_spawns.items()):
            champ_id = int(sp.get('champion_id') or sp.get('thief_id') or 0)
            if not champ_id:
                continue
            obj = by_id.get(champ_id)
            if obj is None or obj.get('dead'):
                owner = str(sp.get('owner') or '').strip()
                if owner and admission.paused(self, owner):
                    continue
                self.dq_spawns.pop(qid, None)
                ordered_clients = list(clients)
                if owner:
                    ordered_clients.sort(
                        key=lambda oc: 0 if ((oc.get('guest') or {}).get('name') or oc.get('name')) == owner else 1
                    )
                for c in ordered_clients:
                    gn = (c.get('guest') or {}).get('name') or c.get('name')
                    if not gn or admission.paused(self, gn):
                        continue
                    if owner and not self._same_dq_party(owner, gn):
                        continue
                    target_owner = owner or gn
                    prec_dq = self._ensure_player(target_owner)
                    qm = next((x for x in (prec_dq.get('active_dynamic_quests') or []) if str(x.get('qid') or x.get('id') or '') == qid and not x.get('completed')), None)
                    if qm is not None:
                        owner_guest = self._find_guest_by_name(ordered_clients, target_owner) or c
                        was_completed = False
                        if isinstance(qm.get('stages'), list):
                            _, was_completed = self._advance_dynamic_quest_stage(target_owner, owner_guest, qm, detail='Defeated target.')
                        else:
                            was_completed = bool(self._complete_dynamic_quest(target_owner, owner_guest, qm, resolution='standard'))
                        if was_completed and owner:
                            for ac in ordered_clients:
                                aname = (ac.get('guest') or {}).get('name') or ac.get('name')
                                if (not aname or aname == target_owner or admission.paused(self, aname)
                                        or not self._same_dq_party(target_owner, aname)):
                                    continue
                                self._grant_xp_and_credits(ac, 150, 75)
                                self._say_to_player(aname, ac, f"[CONTRACT ASSIST] Helped {target_owner} finish '{qm.get('title')}': +150 XP, +75 cr!")
                        break

        # 3. Monitor 4-phase Percentage Raid World Boss (multi-factor HP pool, zero 100%-reset cheese)
        if self.boss and not self.boss.get('flashpoint_managed'):
            bid = self.boss['id']
            if bid is None:
                if now >= self.boss['dead_until']:
                    self._spawn_world_boss(player_count=max(1, len(clients)))
            else:
                bobj = by_id.get(bid)
                if bobj is None or bobj.get('dead'):
                    if getattr(self, 'world_boss_checks', None) is not None:
                        self.world_boss_checks.reset()
                    if getattr(self, 'world_boss_legendary', None) is not None:
                        self.world_boss_legendary.reset()
                    self.boss['id'] = None
                    self.boss['dead_until'] = now + float(self.config.boss_respawn_sec)
                    self.boss_kills += 1
                    raid_heroes = list(living_guests or clients)
                    raid_names = {((c.get('guest') or {}).get('name') or c.get('name')) for c in raid_heroes}
                    for c in raid_heroes:
                        cname = (c.get('guest') or {}).get('name') or c.get('name')
                        party = self._party_of(cname)
                        ops = self.ops_mgr.ops_of(cname) if hasattr(self, 'ops_mgr') else None
                        synergy = 1.0
                        present = 1
                        if party:
                            present = max(present, sum(1 for m in party.get('members', ()) if m in raid_names))
                        if ops:
                            present = max(present, sum(1 for m in self.ops_mgr.members_of(ops) if m in raid_names))
                        if present >= 2:
                            synergy = min(1.36, 1.0 + 0.12 * (present - 1))
                        self._grant_xp_and_credits(
                            c, int(round(self.boss['xp'] * synergy)), int(round(self.boss['credits'] * synergy)),
                        )
                        reward = raids_mod.award_world_boss_rewards(self, c, cname, rng=self.rng)
                        if reward and cname:
                            notice = f"{self.boss['name']} falls. You earned {reward['trophy']}."
                            if reward.get('item'):
                                notice += f" You received {reward['label']}."
                            elif reward.get('unconfirmed_items'):
                                notice += " Gear delivery unconfirmed. Check your inventory."
                            item_receipt.notify(self, c, cname, notice)
                        if hasattr(self, 'bounty_mgr') and self.bounty_mgr is not None and cname:
                            self.bounty_mgr.record_progress(self, cname, 'elite', 1)
                    self._save_players()
                    self._boss_news('fallen', f"{self.boss['name']} was brought down in the {news_mod.place_of(self.zone.zone_id)}",
                                    admin_line=f"[WORLD BOSS SLAIN] {self.boss['name']} defeated!")
                    if hasattr(self, 'merc_mgr') and self.merc_mgr is not None:
                        self.merc_mgr.on_boss_slain(self, self.boss['name'], raid_heroes, now=now)
                else:
                    self._refresh_boss_news(bobj)
                    # GEARCHECK-1: a tier II world boss's lethal gear checks (boss_gear_checks.py).
                    if getattr(self, 'world_boss_checks', None) is None:
                        self.world_boss_checks = boss_gear_checks_mod.WorldBossChecks(self)
                    self.world_boss_checks.tick(self.boss, bobj, clients, by_id, now)
                    # RAID-3: its legendary actions on the shared cadence (boss_legendary.py).
                    if getattr(self, 'world_boss_legendary', None) is None:
                        self.world_boss_legendary = boss_legendary_mod.WorldBossLegendary(self)
                    self.world_boss_legendary.tick(self.boss, bobj, clients, by_id, now,
                                                   check_telegraphs=self.world_boss_checks.telegraphs)
                    hp = int(bobj.get('hp') or 0)
                    mhp = max(self.boss['maxhp'], int(bobj.get('maxhp') or 1))
                    self.boss['maxhp'] = mhp
                    if self.boss.get('ward_active'):
                        prev_hp = int(self.boss.get('ward_last_hp') or self.boss.get('ward_hp_floor') or hp)
                        if hp < prev_hp:
                            raw_dmg = prev_hp - hp
                            # Force Ward mitigates 80% of non-combo damage until shattered by 2-player Force Combo
                            allowed_dmg = max(1, int(round(raw_dmg * 0.20)))
                            mitigated_hp = max(1, prev_hp - allowed_dmg)
                            if mitigated_hp > hp:
                                self._clamp_boss_ward_hp(bid, mitigated_hp)
                                hp = mitigated_hp
                        self.boss['ward_last_hp'] = hp
                    cur_players = max(len(living_guests), len(clients))
                    if (
                        self.boss['phase'] == self.boss['total_phases']
                        and cur_players > max(2, int(self.boss.get('scaled_players') or 1))
                    ):
                        new_extra = min(2.5, 1.0 + 0.25 * max(0, cur_players - 2))
                        base_mhp = int(self.boss.get('base_maxhp') or mhp)
                        new_mhp = max(mhp, int(round(base_mhp * new_extra)))
                        if new_mhp > mhp:
                            try:
                                res_scale = self._sandbox_op('tune_npc', int(bid), int(new_mhp), '-', 'raid_boss', '-', '-')
                                if isinstance(res_scale, dict) and int(res_scale.get('maxhp') or 0) > 0:
                                    new_mhp = int(res_scale['maxhp'])
                            except RuntimeError:
                                pass
                            self.boss['maxhp'] = new_mhp
                            self.boss['scaled_players'] = cur_players
                            mhp = new_mhp
                            self._boss_news('fighting', f"hunters are fighting {self.boss['name']}, and it is not going down easily",
                                            admin_line=f"[WORLD BOSS] {self.boss['name']} surges to {new_mhp} HP to match {cur_players} heroes!")
                    frac_map = {4: 0.75, 3: 0.50, 2: 0.25}
                    while self.boss['phase'] in frac_map and hp <= max(15, int(mhp * frac_map[self.boss['phase']])):
                        self.boss['phase'] -= 1
                        phase_num = self.boss['total_phases'] - self.boss['phase'] + 1
                        if self.config.boss_force_ward and self.boss['phase'] == 3 and not self.boss.get('ward_triggered'):
                            self.boss['ward_triggered'] = True
                            self.boss['ward_active'] = True
                            self.boss['ward_hp_floor'] = hp
                            self.boss['ward_last_hp'] = hp
                            ward_guards = set()
                            for wg_idx, wgtpl in enumerate(('g_assaultdroid01', 'g_sithtroop01')):
                                wgpos = self._safe_point(
                                    (self.boss['anchor'][0] + (2.4 if wg_idx == 0 else -2.4),
                                     self.boss['anchor'][1] - 2.0,
                                     self.boss['anchor'][2]),
                                    clearance=0.75,
                                )
                                wres = self._spawn_hostile_creature(wgtpl, wgpos, tier='mob')
                                if wres:
                                    ward_guards.add(wres[0])
                            self.boss['ward_guards'] = ward_guards
                            try:
                                self._sandbox_op('vfx', 1011, int(bid))
                            except RuntimeError:
                                pass
                            self._callout(
                                f"{self.boss['name']} wraps itself in a shimmering Force Ward. Two fighters striking "
                                f"together with the Force or tech, or an ion, sonic or thermal grenade, can break it.",
                                f"[BOSS FORCE WARD!] {self.boss['name']} raises an impenetrable Force Ward — "
                                f"shatter it with a 2-Player Force/Tech Combo or Ion/Sonic/Thermal Grenades!")
                            self._send_npc_bark(
                                int(bid),
                                self.boss.get('tpl'),
                                hp_ratio=0.5,
                                tier='raid_boss',
                                custom_text='The Force Ward shields me — shatter it if you can!',
                                sound_entry=25,
                                style=2,
                                duration=4.5,
                            )
                        try:
                            self.host.cmd(f'vfx 1011 {int(bid)} - 4.0')
                        except RuntimeError:
                            pass
                        try:
                            self._sandbox_op('tune_npc', int(bid), '-', 120, 'raid_boss', '-', '-')
                        except RuntimeError:
                            pass
                        add_count = 2 if self.boss['phase'] == 1 else 1
                        for a_idx in range(add_count):
                            self._spawn_hostile_creature(
                                self.boss['add_tpl'],
                                (self.boss['anchor'][0] + 2.5 + a_idx * 1.5, self.boss['anchor'][1] - 2.0, self.boss['anchor'][2]),
                                tier='mob',
                            )
                        pct = int(round(frac_map.get(self.boss['phase'] + 1, 0.25) * 100))
                        self._boss_news(
                            'fighting', f"hunters are fighting {self.boss['name']}; it is wounded and calling its kind to it",
                            admin_line=(f"[WORLD BOSS] {self.boss['name']} enters Phase {phase_num}/{self.boss['total_phases']} "
                                        f"({pct}% HP) and summons reinforcements!"),
                        )
