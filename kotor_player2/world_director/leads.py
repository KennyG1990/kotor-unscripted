"""Leads that come to the player, delivered in the world (GUIDE-3).

`kotor_player2.leads` decides when a lead fires and where it points. This mixin puts it in front of the player:
an envoy or courier who walks up in a safe zone, a comlink call anywhere else, a datapad on a fallen enemy, or a
bounty notice at the job board. Every lead is worded by the model when one is reachable and checked before it is
said, falls back to a written line otherwise, and leaves an entry in the player's quest journal. Following a lead
moves it on: arriving where it points, meeting the person it names, then joining or taking the work.
"""
from __future__ import annotations

import base64
import json
import math

from .. import area_card as area_mod
from .. import factions as factions_mod
from .. import leads as leads_mod
from .. import sandbox as sandbox_mod
from .. import story_director as story_mod
from ..mmo_server import admission

LEAD_TICK_SEC = 4.0
MESSENGER_START_M = (6.0, 9.0)   # an envoy or courier appears this far off and walks up
MESSENGER_STOP_M = 1.6
MESSENGER_WALK_MPS = 1.7         # a walking pace: the message is spoken once they have reached the player
NO_LEAD_KINDS = ('flashpoint', 'raid')


def _xy(pos):
    if isinstance(pos, (list, tuple)) and len(pos) >= 2:
        try:
            x, y = float(pos[0]), float(pos[1])
        except (TypeError, ValueError):
            return None
        if math.isfinite(x) and math.isfinite(y):
            return x, y
    return None


class LeadsMixin:
    """Recruiters, couriers, comlink calls, datapads and bounty notices that find the player."""

    def _lead_clock(self) -> float:
        return leads_mod.now_ts()

    def _lead_state(self):
        st = getattr(self, '_leads_rt', None)
        if st is None:
            st = dict(next_tick=0.0, first_seen={}, messengers={}, pending=[])
            self._leads_rt = st
            if not hasattr(self, 'lead_log'):
                self.lead_log = []
        return st

    def _lead_log(self, **entry):
        log = getattr(self, 'lead_log', None)
        if log is None:
            self.lead_log = log = []
        log.append(entry)
        del log[:-60]

    def _lead_installed(self, zid: str) -> bool:
        return bool(sandbox_mod.zone_installed(getattr(self, 'game_dir', None), zid)
                    or sandbox_mod.zone_installed(getattr(self, 'root', None), zid))

    # --- the tick ---

    def _tick_leads(self, now_mono: float, clients) -> None:
        st = self._lead_state()
        if st['pending']:
            self._flush_pending_leads(self._lead_clock())
        if now_mono < st['next_tick']:
            return
        st['next_tick'] = now_mono + LEAD_TICK_SEC
        now = self._lead_clock()
        self._walk_off_messengers(now)
        if st.get('welcomes'):
            self._due_welcomes(now, clients)
        if getattr(self.zone, 'kind', '') in NO_LEAD_KINDS:
            return
        for c in clients or ():
            g = c.get('guest') or {}
            pname = g.get('name') or c.get('name')
            if not pname or admission.service_blocked(self, pname):
                continue
            try:
                self._consider_leads_for(pname, c, now)
            except (RuntimeError, KeyError, TypeError, ValueError) as err:
                self._lead_log(kind='error', player=pname, error=f'{type(err).__name__}: {err}'[:160])

    def _consider_leads_for(self, pname: str, guest: dict, now: float):
        if admission.service_blocked(self, pname):
            return None
        st = self._lead_state()
        st['first_seen'].setdefault(pname, now)
        if pname in (getattr(self, '_pending_greetings', None) or {}):
            return None  # the greeter speaks first
        if any(m.get('player') == pname for m in st['messengers'].values()):
            return None
        if now - st['first_seen'][pname] < leads_mod.SETTLE_SEC:
            return None  # let them arrive: the greeting and the locals come first
        prec = self._ensure_player(pname)
        lvl = int(self._effective_level(guest))
        if 'start_level' not in leads_mod.book(prec):
            leads_mod.book(prec)['start_level'] = lvl     # the level they began at is not a milestone they earned
            self._dirty_players.add(pname)
        ok, _why = leads_mod.can_fire(prec, now)
        if not ok:
            return None
        gm = str(getattr(self.config, 'galaxy_mode', 'k1') or 'k1')
        safe = bool(self._zone_is_safe())
        broker = getattr(self, 'quest_broker', None)
        has_broker = isinstance(broker, dict) and int(broker.get('id') or 0) > 0

        if (has_broker and safe and leads_mod.fresh_for_work(prec) and not leads_mod.has_key(prec, 'work:first')
                and now - st['first_seen'][pname] >= leads_mod.FIRST_WORK_DELAY_SEC):
            return self._deliver_lead(pname, guest, self._work_lead(pname, guest, broker, lvl, now), now)

        rc = leads_mod.due_rank_call(prec)
        if rc is not None:
            spec, idx, title = rc
            return self._deliver_lead(pname, guest, leads_mod.rank_lead(self.rng, now, spec, gm, idx, title, level=lvl), now)

        rm = leads_mod.due_rep_mark(prec)
        if rm is not None:
            fid, mark = rm
            spec = leads_mod.pick_faction(prec, lvl, gm, here_zone=self.zone, rng=self.rng,
                                          installed=self._lead_installed, prefer=(fid,),
                                          jedi_unlock_level=int(getattr(self.config, 'jedi_unlock_level', 8)))
            key = f'rep:{fid}:{mark}'
            if spec is None:
                leads_mod.consume_key(prec, key)
            else:
                return self._deliver_lead(pname, guest, self._recruit(prec, spec, gm, key=key, level=lvl, now=now,
                                                                      reason='your standing with them has grown'), now)

        mark = leads_mod.due_level_mark(prec, lvl, gm)
        if mark is not None:
            key = f'level:{mark}'
            spec = leads_mod.pick_faction(prec, lvl, gm, here_zone=self.zone, rng=self.rng,
                                          installed=self._lead_installed,
                                          jedi_unlock_level=int(getattr(self.config, 'jedi_unlock_level', 8)))
            if spec is None:
                leads_mod.consume_key(prec, key)
                self._dirty_players.add(pname)
            else:
                newcomer = mark <= int(leads_mod.book(prec).get('start_level') or 0)
                why = ('a capable newcomer they want to meet before their rivals do' if newcomer
                       else f'word of what you have done out there has spread (level {lvl})')
                return self._deliver_lead(pname, guest, self._recruit(prec, spec, gm, key=key, level=lvl, now=now,
                                                                      reason=why), now)

        if (has_broker and self.zone.is_hub and int(prec.get('quests_completed') or 0) > 0
                and not [q for q in (prec.get('active_dynamic_quests') or ()) if isinstance(q, dict) and not q.get('completed')]):
            key = f'notice:{self.zone.zone_id}:{lvl // 3}'
            if not leads_mod.has_key(prec, key):
                lead = self._notice_lead(pname, guest, broker, lvl, now, key)
                if lead is None:
                    leads_mod.consume_key(prec, key)
                else:
                    return self._deliver_lead(pname, guest, lead, now)
        return None

    # --- building leads from this zone ---

    def _recruit(self, prec, spec, gm, *, key, level, now, reason):
        form = 'emissary' if self._zone_is_safe() else 'call'
        lead = leads_mod.recruit_lead(self.rng, now, prec, spec, gm, key=key, form=form, level=level, reason=reason)
        if form == 'emissary':
            lead['contact'] = leads_mod.envoy_contact(spec, self.rng, self._names_here())
        return lead

    def _names_here(self) -> list:
        """Everyone with a name in this zone: the greeter, the broker, the merchant, the hub's people."""
        names = [(area_mod.GREETERS.get(self.zone.zone_id) or {}).get('name')]
        for rec in (getattr(self, 'quest_broker', None), getattr(self, 'zone_consignment_vendor', None)):
            if isinstance(rec, dict):
                names.append(rec.get('name'))
        names += [r.get('name') for r in (getattr(self, 'hub_legends', None) or {}).values() if isinstance(r, dict)]
        return [n for n in names if n]

    def _work_lead(self, pname, guest, broker, level, now):
        here = (guest.get('guest') or {}).get('position')
        where = area_mod.direction_words(here, broker.get('pos')) if here else ''
        target = dict(zone_id=self.zone.zone_id, zone_label=self.zone.label, planet=self.zone.planet,
                      place='the job board', where=where or 'close by', npc_tag=str(broker.get('tag') or ''),
                      npc_name=str(broker.get('name') or 'the broker'), npc_title=str(broker.get('title') or ''))
        contact = dict(name=leads_mod.courier_name(self.rng, self._names_here()), title='courier', faction='', faction_id='')
        return leads_mod.make_lead(self.rng, now, key='work:first', kind='work', form='courier', contact=contact,
                                   target=target, reason='a newcomer with no work yet', level=level)

    def _notice_lead(self, pname, guest, broker, level, now, key):
        gm = str(getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1')
        offers = []
        try:
            offers = story_mod.StoryDirector.compose_offers_for_player(
                self._ensure_player(pname), self.zone, player_name=pname, player_level=level,
                planet_hunting_zone=sandbox_mod.PLANET_HUNTING_ZONE.get(self.zone.planet),
                rng=self.rng, galaxy_mode=gm,
            )
        except (RuntimeError, KeyError, TypeError, ValueError):
            offers = []
        pick = None
        for off in offers:
            tz = str(off.get('target_zone') or '').strip().lower()
            if tz and tz in sandbox_mod.ZONE_BY_ID and leads_mod.zone_reachable(tz, level, gm, self._lead_installed):
                if 'bounty' in str(off.get('archetype') or '') or pick is None:
                    pick = (off, tz)
        if pick is None:
            return None
        off, tz = pick
        zs = sandbox_mod.ZONE_BY_ID[tz]
        place = zs.label.split(' — ')[-1].split(' - ')[-1].strip()
        target = dict(zone_id=self.zone.zone_id, zone_label=self.zone.label, planet=self.zone.planet,
                      place='the job board', npc_tag=str(broker.get('tag') or ''),
                      npc_name=str(broker.get('name') or 'the broker'), npc_title=str(broker.get('title') or ''))
        contact = dict(name=str(broker.get('name') or 'the broker'), title=str(broker.get('title') or ''), faction='',
                       faction_id='')
        lead = leads_mod.make_lead(self.rng, now, key=key, kind='notice', form='notice', contact=contact,
                                   target=target, reason='new work posted', level=level,
                                   extra=dict(notice_title=str(off.get('title') or '')[:60],
                                              notice_place=f'{place} on {zs.planet}', notice_zone=tz,
                                              offer=off))
        # The board shows this very contract until the player takes it.
        board = list(getattr(self, 'board_offers', None) or [])
        if not any(str(b.get('qid')) == str(off.get('qid')) for b in board):
            self.board_offers = [off] + board[:2]
        return lead

    # --- delivery ---

    def _deliver_lead(self, pname: str, guest: dict, lead: dict, now: float) -> dict:
        prec = self._ensure_player(pname, mark_dirty=True)
        if lead.get('kind') not in ('work', 'notice'):
            lead.setdefault('route', leads_mod.route_words(self.zone.zone_id, (lead.get('target') or {}).get('zone_id')))
            lead.setdefault('first_step', self._first_step_words(lead['route'], (guest.get('guest') or {}).get('position')))
        fallback_line = leads_mod.fallback_line(lead, pname, self.rng)
        lead['line'], lead['source'] = fallback_line, 'pending'
        leads_mod.record(prec, lead)
        if lead.get('recruit_key'):
            leads_mod.consume_key(prec, lead['recruit_key'])
        self._dirty_players.add(pname)
        self._save_players()
        if lead['form'] in ('emissary', 'courier'):
            self._send_messenger(pname, guest, lead, now)
        fallback = dict(spoken=fallback_line, npc_bark='', source='fallback')
        router = getattr(self, 'ai_router', None)
        if (router is not None and getattr(router, 'has_live_backend', lambda: False)()
                and hasattr(router, 'voice_lead') and hasattr(router, 'submit_async')):
            packet = self._lead_packet(pname, guest, prec, lead)
            queued, _status = router.submit_async(
                f"lead:{pname}:{lead['id']}", 'npc:lead',
                lambda p=packet, fb=fallback: router.voice_lead(p, fallback=fb),
                lambda res, pn=pname, ge=guest, lid=lead['id'], fl=fallback_line: self._emit_lead(pn, ge, lid, res, fl),
                fallback=fallback,
                timeout_sec=28.0,
                bypass_cooldown=True,
            )
            if queued:
                return lead
        self._emit_lead(pname, guest, lead['id'], fallback, fallback_line)
        return lead

    def _lead_packet(self, pname, guest, prec, lead):
        g = guest.get('guest') or {}
        return dict(
            form=lead['form'], kind=lead['kind'], contact=lead.get('contact'), target=lead.get('target'),
            reason=lead.get('reason'), deed=leads_mod.recent_deed(prec), where=(lead.get('target') or {}).get('where'),
            route=lead.get('route'), first_step=lead.get('first_step'),
            notice_title=lead.get('notice_title'), notice_place=lead.get('notice_place'), camp=lead.get('camp'),
            zone_label=self.zone.label,
            player=dict(name=pname, level=self._effective_level(guest),
                        class_key=str(prec.get('class_key') or g.get('class_key') or 'spacer')),
        )

    def _flush_pending_leads(self, now):
        st = self._lead_state()
        due = [p for p in st['pending'] if now >= p['due']]
        st['pending'] = [p for p in st['pending'] if now < p['due']]
        for p in due:
            self._emit_lead(p['pname'], p['guest'], p['lead_id'], p['res'], p['fallback_line'], waited=True)

    def _emit_lead(self, pname, guest, lead_id, res, fallback_line, *, waited=False):
        mess = self._lead_state()['messengers'].get(lead_id)
        if mess and not waited and self._lead_clock() < float(mess.get('arrive_at') or 0.0):
            self._lead_state()['pending'].append(dict(due=float(mess['arrive_at']), pname=pname, guest=guest,
                                                      lead_id=lead_id, res=res, fallback_line=fallback_line))
            return
        res = res if isinstance(res, dict) else {}
        prec = self._ensure_player(pname, mark_dirty=True)
        lead = leads_mod.find(prec, lead_id)
        if lead is None:
            return
        speaker = (lead.get('contact') or {}).get('name') or ''
        spoken = story_mod._clean_spoken_dialogue(str(res.get('spoken') or ''), speaker)
        line, used_model = leads_mod.accept_line(spoken, lead, fallback_line, self._way_names())
        lead['line'] = line
        lead['source'] = (str(res.get('source') or 'model') if used_model else 'fallback')
        lead['model'] = str(res.get('model') or '') if used_model else ''
        if spoken and not used_model:
            lead['rejected_model_line'] = spoken[:200]
        self._dirty_players.add(pname)
        self._save_players()
        prefix = leads_mod.prefix_for(lead)
        budget = min(story_mod.CHAT_WIRE_MAX_CHARS - len(prefix), story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
        said = []
        for part in leads_mod.split_for_chat(line, budget):
            body = story_mod._clip_chat(part, story_mod.CHAT_WIRE_MAX_CHARS - len(prefix),
                                        story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
            self._say_private(pname, guest, prefix + body)
            said.append(prefix + body)
        body = ' '.join(s[len(prefix):] for s in said)
        bark = ' '.join(str(res.get('npc_bark') or '').split())[:72] if used_model else ''
        mess = self._lead_state()['messengers'].get(lead_id)
        broker = getattr(self, 'quest_broker', None)
        bark_id = int(mess.get('id') or 0) if mess else 0
        if lead.get('form') == 'notice' and isinstance(broker, dict):
            bark_id, bark = int(broker.get('id') or 0), (bark or 'New bounty on the board!')
        if bark and bark_id > 0 and leads_mod.is_clean(bark):
            try:
                self._sandbox_op('npc_bark', bark_id, -1, 0, '3.5', bark)
            except RuntimeError:
                pass
        self._push_lead_journal(pname, guest, lead, notify=True)
        self._lead_log(kind='lead', player=pname, id=lead_id, form=lead.get('form'), lead_kind=lead.get('kind'),
                       target=(lead.get('target') or {}).get('npc_name'), place=(lead.get('target') or {}).get('place'),
                       source=lead['source'], model=lead.get('model', ''), line=prefix + body,
                       at=round(self._lead_clock(), 2), waited=bool(waited))

    def _push_lead_journal(self, pname, guest, lead, *, notify: bool):
        tref = str(int(guest['id'])) if isinstance(guest, dict) and guest.get('id') is not None else pname
        payload = leads_mod.journal_payload(lead, notify=notify)
        b64 = base64.b64encode(json.dumps(payload, separators=(',', ':')).encode('utf-8')).decode('ascii')
        try:
            self._sandbox_op('journal_to', tref, b64)
        except RuntimeError:
            pass

    # --- envoys and couriers who walk up ---

    def _way_names(self) -> list:
        """The names of the terminals standing in this zone: the only transits and terminals a line may name."""
        return [str(r.get('name')) for r in (getattr(self, 'terminals', None) or {}).values()
                if isinstance(r, dict) and r.get('name')]

    def _first_step_words(self, route: str, from_pos) -> str:
        """Where the first leg of a route starts in this zone, as a place the player can see: the transit kiosk or the
        ship's docking terminal, with a direction. Blind testers told "take local transit" walked the hub looking."""
        route = str(route or '')
        if route.startswith('local transit'):
            roles = ('local_transit', 'shuttle_term')
        elif route.startswith('your ship'):
            roles = ('ebon_board', 'shuttle_term')
        else:
            return ''
        for role in roles:
            rec = (getattr(self, 'terminals', None) or {}).get(role)
            if rec and rec.get('pos'):
                where = area_mod.direction_words(from_pos, rec['pos']) if from_pos else ''
                return f"the {rec.get('name') or 'terminal'}" + (f", {where}" if where else '')
        return ''

    def _send_messenger(self, pname, guest, lead, now):
        here = (guest.get('guest') or {}).get('position')
        hx = _xy(here)
        if hx is None:
            return 0
        z = float(here[2]) if len(here) > 2 else 0.0
        ang = self.rng.uniform(0.0, 2.0 * math.pi)
        dist = self.rng.uniform(*MESSENGER_START_M)
        start = (hx[0] + dist * math.cos(ang), hx[1] + dist * math.sin(ang), z)
        walk_pts = getattr(self, '_vendor_walkable_pts', None) or ()
        near = [p for p in walk_pts if _xy(p) and MESSENGER_START_M[0] - 2 <= math.hypot(p[0] - hx[0], p[1] - hx[1]) <= MESSENGER_START_M[1] + 3]
        if near:
            p = near[self.rng.randrange(len(near))]
            start = (float(p[0]), float(p[1]), float(p[2]) if len(p) > 2 else z)
        c = lead.get('contact') or {}
        tag = f"p2lead_{lead['id']}"[:28]
        payload = dict(name=str(c.get('name') or 'Courier'), tag=tag, class_slot=1, alignment=50,
                       armor_tpl='g_a_clothes01', weapon_tpl='')
        encoded = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode('utf-8')).decode('ascii')
        try:
            res = self.host.state(f'cooplegend {encoded}')
            nid = int((res or {}).get('id') or 0)
        except (RuntimeError, TypeError, ValueError):
            return 0
        if nid <= 0:
            return 0
        for op in (('move', str(nid), f'{start[0]:.2f}', f'{start[1]:.2f}', f'{start[2]:.2f}'), ('set_faction', nid, 5),
                   ('interact_register', nid, f'hqnpc_{tag[:24]}')):
            try:
                self._sandbox_op(*op)
            except RuntimeError:
                pass
        stop = (hx[0] + MESSENGER_STOP_M * math.cos(ang), hx[1] + MESSENGER_STOP_M * math.sin(ang))
        try:
            self.host.cmd(f'moveto {stop[0]:.2f} {stop[1]:.2f} run=0 @{nid}')
        except RuntimeError:
            pass
        walk = max(0.0, math.hypot(stop[0] - start[0], stop[1] - start[1]))
        # Someone the player can click or answer while they wait: they know the message and the way there.
        self.hub_legends[tag] = dict(
            id=nid, tag=tag, name=str(c.get('name') or 'Courier'), title=str(c.get('title') or 'courier'),
            role='messenger', faction_id='', talkRequests=0, pos=[stop[0], stop[1], z], lead_id=lead['id'],
            message=leads_mod.messenger_brief(lead, pname),
        )
        self._lead_state()['messengers'][lead['id']] = dict(
            id=nid, tag=tag, player=pname, lead_id=lead['id'], start=list(start), arrive_at=now + walk / MESSENGER_WALK_MPS,
            leave_at=now + leads_mod.COURIER_STAY_SEC,
        )
        return nid

    def _walk_off_messengers(self, now):
        mess = self._lead_state()['messengers']
        for lid, m in list(mess.items()):
            if now < float(m.get('leave_at') or 0.0):
                continue
            mess.pop(lid, None)
            (getattr(self, 'hub_legends', None) or {}).pop(m.get('tag'), None)
            nid = int(m.get('id') or 0)
            if nid <= 0:
                continue
            try:
                self._sandbox_op('remove_object', nid)
            except RuntimeError:
                pass

    # --- following a lead ---

    def _present_faction_npcs(self):
        return [r for r in (getattr(self, 'hub_legends', None) or {}).values()
                if isinstance(r, dict) and r.get('faction_id') and int(r.get('id') or 0) > 0]

    def _leads_on_arrival(self, pname: str, guest: dict, now_mono: float | None = None) -> int:
        """Reaching the zone a lead points to moves it on; a lead whose person is gone is re-pointed or withdrawn."""
        st = self._lead_state()
        now = self._lead_clock()
        st['first_seen'][pname] = now
        prec = self._ensure_player(pname)
        # A read-only arrival must not create an empty book after the profile checkpoint.
        if 'lead_book' not in prec:
            return 0
        changed = 0
        for lead in leads_mod.open_leads(prec):
            t = lead.get('target') or {}
            if lead.get('kind') in ('work', 'notice'):
                continue
            if t.get('zone_id') != self.zone.zone_id:
                # Still on the way: the journal's "Way there" now starts from here.
                way = leads_mod.route_words(self.zone.zone_id, t.get('zone_id'))
                if way and way != lead.get('route'):
                    lead['route'] = way
                    changed += 1
                    self._push_lead_journal(pname, guest, lead, notify=False)
                continue
            if leads_mod.repoint(lead, self._present_faction_npcs()) is None:
                leads_mod.set_status(lead, 'withdrawn', now, note=f"{t.get('npc_name')} is not here, and no one will say where they went.")
            elif lead.get('status') == 'open':
                leads_mod.set_status(lead, 'arrived', now)
                if not lead.get('welcomed_at'):
                    st.setdefault('welcomes', {})[lead['id']] = dict(
                        pname=pname, due=now + self.rng.uniform(*leads_mod.WELCOME_DELAY))
            changed += 1
            self._push_lead_journal(pname, guest, lead, notify=False)
        if changed:
            self._dirty_players.add(pname)
            self._save_players()
        return changed

    def _due_welcomes(self, now: float, clients) -> None:
        """The person a lead named calls the player over, once, a little after they arrive (GUIDE-3)."""
        st = self._lead_state()
        here = {((c.get('guest') or {}).get('name') or c.get('name')): c for c in clients or ()}
        for lid, w in list(st['welcomes'].items()):
            if now < float(w.get('due') or 0.0):
                continue
            st['welcomes'].pop(lid, None)
            guest = here.get(w.get('pname'))
            if guest is None:
                continue                        # they left again
            prec = self._ensure_player(w['pname'], mark_dirty=True)
            lead = leads_mod.find(prec, lid)
            if lead is None or lead.get('status') != 'arrived' or lead.get('welcomed_at'):
                continue                        # they already spoke with them, or were already called over
            npc = (getattr(self, 'hub_legends', None) or {}).get((lead.get('target') or {}).get('npc_tag'))
            if not isinstance(npc, dict) or int(npc.get('id') or 0) <= 0:
                continue
            self._welcome(w['pname'], guest, prec, lead, npc, now)

    def _welcome(self, pname, guest, prec, lead, npc, now):
        lead['welcomed_at'] = now
        self._dirty_players.add(pname)
        ppos = (guest.get('guest') or {}).get('position')
        where = area_mod.direction_words(ppos, npc.get('pos')) if ppos and npc.get('pos') else ''
        fallback_line = leads_mod.welcome_fallback(lead, pname, where)
        fallback = dict(spoken=fallback_line, npc_bark='', source='fallback')
        router = getattr(self, 'ai_router', None)
        if (router is not None and getattr(router, 'has_live_backend', lambda: False)()
                and hasattr(router, 'voice_lead') and hasattr(router, 'submit_async')):
            packet = dict(self._lead_packet(pname, guest, prec, lead), mode='welcome', where=where)
            queued, _status = router.submit_async(
                f"welcome:{pname}:{lead['id']}", 'npc:lead',
                lambda p=packet, fb=fallback: router.voice_lead(p, fallback=fb),
                lambda res, pn=pname, ge=guest, lid=lead['id'], fl=fallback_line, n=npc: self._emit_welcome(pn, ge, lid, res, fl, n),
                fallback=fallback,
                timeout_sec=28.0,
                bypass_cooldown=True,
            )
            if queued:
                return
        self._emit_welcome(pname, guest, lead['id'], fallback, fallback_line, npc)

    def _emit_welcome(self, pname, guest, lead_id, res, fallback_line, npc):
        res = res if isinstance(res, dict) else {}
        prec = self._ensure_player(pname, mark_dirty=True)
        lead = leads_mod.find(prec, lead_id)
        if lead is None:
            return
        name = str((lead.get('target') or {}).get('npc_name') or npc.get('name') or '')
        spoken = story_mod._clean_spoken_dialogue(str(res.get('spoken') or ''), name)
        line, used_model = leads_mod.accept_welcome(spoken, lead, pname, fallback_line, self._way_names())
        lead['welcome_line'] = line
        lead['welcome_source'] = (str(res.get('source') or 'model') if used_model else 'fallback')
        if spoken and not used_model:
            lead['rejected_welcome_line'] = spoken[:200]
        self._dirty_players.add(pname)
        self._save_players()
        prefix = f"[{name}] "
        budget = min(story_mod.CHAT_WIRE_MAX_CHARS - len(prefix), story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
        said = []
        for part in leads_mod.split_for_chat(line, budget):
            body = story_mod._clip_chat(part, story_mod.CHAT_WIRE_MAX_CHARS - len(prefix),
                                        story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
            self._say_private(pname, guest, prefix + body)
            said.append(prefix + body)
        bark = ' '.join(str(res.get('npc_bark') or '').split())[:72] if used_model else ''
        if not (bark and leads_mod.is_clean(bark)):
            bark = f"{pname}! Over here!"
        try:
            self._sandbox_op('npc_bark', int(npc['id']), -1, 0, '3.5', bark)
        except RuntimeError:
            pass
        self._lead_log(kind='welcome', player=pname, id=lead_id, npc=name, source=lead['welcome_source'],
                       model=str(res.get('model') or '') if used_model else '', line=' '.join(said), bark=bark,
                       at=round(self._lead_clock(), 2))

    def _lead_note_for_npc(self, pname: str, npc_rec: dict, guest: dict | None = None) -> str:
        """Called when a player talks to someone: if a lead named them, they know why the player came."""
        prec = self._ensure_player(pname)
        now = self._lead_clock()
        for lead in reversed(leads_mod.open_leads(prec)):
            t = lead.get('target') or {}
            if t.get('zone_id') and t.get('zone_id') != self.zone.zone_id:
                continue
            if not leads_mod.matches_npc(lead, npc_rec):
                continue
            if lead.get('kind') == 'rank':
                leads_mod.set_status(lead, 'done', now)
            elif lead.get('status') in ('open', 'arrived'):
                leads_mod.set_status(lead, 'followed', now)
            self._dirty_players.add(pname)
            self._push_lead_journal(pname, guest or pname, lead, notify=False)
            return leads_mod.note_for_npc(lead)
        return ''

    def _leads_on_progress(self, pname: str, guest: dict, *, faction_id: str = '', quest: dict | None = None) -> int:
        """The journey moved on: joining (an induction began) or taking work closes the leads that pointed there."""
        prec = self._ensure_player(pname, mark_dirty=True)
        now = self._lead_clock()
        done = 0
        for lead in leads_mod.open_leads(prec):
            hit = False
            if faction_id and lead.get('kind') == 'recruit' and lead.get('faction_id') == faction_id:
                hit = True
            if quest is not None and lead.get('kind') in ('work', 'notice'):
                hit = True
            if hit:
                leads_mod.set_status(lead, 'done', now)
                self._push_lead_journal(pname, guest, lead, notify=False)
                self._lead_log(kind='done', player=pname, id=lead.get('id'), lead_kind=lead.get('kind'))
                done += 1
        if done:
            self._dirty_players.add(pname)
            self._save_players()
        return done

    # --- datapads on fallen enemies ---

    def _leads_on_kill(self, camp: dict, recipients) -> dict | None:
        if not recipients or self._zone_is_safe():
            return None
        buyers = leads_mod.datapad_buyers((camp or {}).get('name'))
        if not buyers or self.rng.random() >= leads_mod.DATAPAD_CHANCE:
            return None
        c = recipients[0]
        pname = (c.get('guest') or {}).get('name') or c.get('name')
        if not pname:
            return None
        prec = self._ensure_player(pname)
        now = self._lead_clock()
        last_pad = max((float(r.get('at') or 0.0) for r in leads_mod.book(prec)['leads'] if r.get('form') == 'datapad'), default=0.0)
        if now - last_pad < leads_mod.DATAPAD_GAP_SEC or not leads_mod.can_fire(prec, now)[0]:
            return None
        lvl = int(self._effective_level(c))
        gm = str(getattr(self.config, 'galaxy_mode', 'k1') or 'k1')
        spec = leads_mod.pick_faction(prec, lvl, gm, here_zone=self.zone, rng=self.rng, installed=self._lead_installed,
                                      prefer=buyers, jedi_unlock_level=int(getattr(self.config, 'jedi_unlock_level', 8)))
        if spec is None:
            return None
        lead = leads_mod.recruit_lead(self.rng, now, prec, spec, gm, key=f"datapad:{spec.faction_id}", form='datapad',
                                      level=lvl, reason=f"found on a fallen {camp.get('name')}")
        lead['camp'] = str(camp.get('name') or '')
        lead['contact'] = dict(name='', title='', faction=spec.name, faction_id=spec.faction_id)
        return self._deliver_lead(pname, c, lead, now)
