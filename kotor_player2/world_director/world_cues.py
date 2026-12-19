"""World events as cues in the world (GUIDE-4): the ground shakes, locals talk, a contact calls.

Event sources call `world_event(...)` with facts (what, where, which phase) instead of saying a banner. The raw line
goes to the admin log only. Each tick, players in a zone the event reaches feel tremors where the ground moves, and,
once per event, get a comlink call from someone on the same planet. Hub locals remark on the leading event in
passing (through GUIDE-2's overheard remarks) and know it when spoken to (the news block of grounded talk). The
model words the call and the remarks from the facts; written lines stand in when it does not answer.
"""
from __future__ import annotations

import time

from .. import leads as leads_mod
from .. import story_director as story_mod
from .. import world_news as news_mod
from ..mmo_server import admission

END_PHASES = news_mod.END_WORDS
AFTERMATH_SEC = 90.0          # locals say an event is over for this long, then stop talking of it
CALL_DELAY_SEC = (8.0, 20.0)  # a contact calls this long after the news reaches the player's zone
CALL_SETTLE_SEC = 45.0        # nobody calls a player in their first moments in a zone
HERE_SETTLE_SEC = 6.0         # but a contact who already called guides them in soon after they arrive
EVENT_CALL_GAP_SEC = 240.0    # between two event calls to one player
TITLES = ('harbor', 'sergeant', 'inspector', 'liaison', 'captain', 'master', 'officer')


def short_name(name: str) -> str:
    """How a caller gives their name: 'Harbor Liaison Tavvik' says 'Tavvik', 'Pell Dorrin' says 'Pell'."""
    parts = str(name or '').split()
    if len(parts) < 2 or name == 'Port Control':
        return str(name or '')
    return parts[-1] if parts[0].lower() in TITLES else parts[0]


class WorldCuesMixin:
    """The daemon side of world news: effects, talk and calls."""

    def _news(self) -> news_mod.WorldNews:
        wn = getattr(self, '_world_news', None)
        if wn is None:
            wn = news_mod.WorldNews(getattr(self, 'server_dir', None))
            self._world_news = wn
        return wn

    def _news_clock(self) -> float:
        return time.time()

    def _cue_log(self, **entry) -> None:
        log = getattr(self, 'cue_log', None)
        if log is None:
            log = self.cue_log = []
        log.append(entry)
        del log[:-80]

    def _callout(self, seen: str, admin: str = '') -> None:
        """A fight callout (#268): players hear what they see, in plain words; admins also get the raw line."""
        self._say(seen)
        if admin:
            self._log_admin(admin)

    def _log_admin(self, text: str) -> None:
        """A raw line for admins (RCON and the server's event list), never sent to players."""
        clean = ' '.join(str(text or '').split())[:180]
        events = getattr(self, 'events', None)
        if clean and isinstance(events, list):
            events.append(clean)
            del events[:-20]

    def world_event(self, kind: str, *, phase: str, what: str, zone_id: str = '', key: str = '', name: str = '',
                    pos=None, galaxy_wide: bool = False, ttl: float | None = None, admin_line: str = '') -> dict:
        """Record an event at a real place and start its cues. Returns the news item."""
        zid = str(zone_id or getattr(getattr(self, 'zone', None), 'zone_id', '') or '')
        self._log_admin(admin_line or f'{kind} {phase} at {zid}: {what}')
        now = self._news_clock()
        if phase in END_PHASES:
            ttl = AFTERMATH_SEC
        item = news_mod.make_item(kind, zid, phase=phase, what=what, now=now, key=key, ttl=ttl,
                                  galaxy_wide=galaxy_wide, name=name, pos=pos)
        old = self._news().items.get(item['id'])
        changed = not old or old.get('phase') != item['phase'] or old.get('what') != item['what']
        item['remarks'] = [] if changed else list(old.get('remarks') or ())
        item = self._news().post(item)
        if not changed:
            return item                        # the same news kept fresh: no new words, no new jolt
        self._cue_log(kind='news', at=round(now, 2), id=item['id'], phase=item['phase'], zone=zid, what=item['what'])
        if item['phase'] not in END_PHASES:
            self._next_tremor_at = {}          # a change of phase is felt at once
        if not str(item.get('id') or '').startswith('freight:'):
            self._word_news_remarks(item)
        hub_sim = getattr(self, 'hub_memory_sim', None)
        if hub_sim is not None:
            try:
                hub_sim.on_world_event(self, kind=kind, phase=phase, pos=pos, key=item['id'])
            except Exception:
                pass
        caravan_sim = getattr(self, 'caravan_sim', None)
        if caravan_sim is not None and not str(item.get('id') or '').startswith('freight:'):
            try:
                caravan_sim.on_world_event(zid, kind=kind, phase=phase, key=item['id'])
            except Exception:
                pass
        return item

    def end_world_event(self, key: str) -> None:
        self._news().end(key)

    def _word_news_remarks(self, item: dict) -> None:
        """Ask the model, once per phase, for what locals say about it; every shard's locals then use the same words."""
        router = getattr(self, 'ai_router', None)
        if (router is None or not getattr(router, 'has_live_backend', lambda: False)()
                or not hasattr(router, 'voice_news') or not hasattr(router, 'submit_async')):
            return
        packet = dict(mode='remarks', kind=item['kind'], phase=item['phase'], what=item['what'], place=item['place'],
                      planet=item['planet'], name=item.get('name'), zone_label=item['place'])
        fallback = dict(remark1='', remark2='', remark3='', source='fallback')

        def _store(res, iid=item['id'], phase=item['phase']):
            res = res if isinstance(res, dict) else {}
            cur = self._news().items.get(iid)
            if not cur or cur.get('phase') != phase:
                return
            got = [news_mod.accept_remark(res.get(f'remark{i}'), cur) for i in (1, 2, 3)]
            got = [g for g in got if g]
            self._cue_log(kind='remarks', id=iid, phase=phase, source=str(res.get('source') or 'fallback'),
                          model=str(res.get('model') or ''), kept=len(got), lines=got)
            if got:
                cur = dict(cur, remarks=got)
                self._news().post(cur)

        router.submit_async(f"news:{item['id']}:{item['phase']}", 'npc:news',
                            lambda p=packet, fb=fallback: router.voice_news(p, fallback=fb), _store,
                            fallback=fallback, timeout_sec=28.0, bypass_cooldown=True)

    # --- each tick ---

    def _tick_world_cues(self, now: float, clients) -> None:
        zid = getattr(getattr(self, 'zone', None), 'zone_id', '')
        items = self._news().felt_in(zid, self._news_clock())
        if items and getattr(self, 'hub_memory_sim', None) is not None:
            try:
                self.hub_memory_sim.sync_world_news(self, items)
            except Exception:
                pass
        if not items or not clients:
            return
        if not hasattr(self, '_next_tremor_at'):
            self._next_tremor_at = {}
        for c in clients:
            g = c.get('guest') or {}
            pname = str(g.get('name') or c.get('name') or '')
            if not pname or admission.service_blocked(self, pname):
                continue
            felt = [(news_mod.tremor_for(i, zid, g.get('position')), i) for i in items]
            felt = [f for f in felt if f[0]]
            if felt and now >= self._next_tremor_at.get(pname, 0.0):
                how, item = max(felt, key=lambda f: (f[0] == 'heavy', f[1].get('priority', 0)))
                self._next_tremor_at[pname] = now + self.rng.uniform(*news_mod.TREMOR_GAP_SEC)
                self._shake_player(pname, heavy=how == 'heavy', item=item, pos=g.get('position'))
            for item in items:
                if 'call' in news_mod.cues_for(item, zid):
                    self._maybe_event_call(pname, c, item, now)

    def _shake_player(self, pname: str, *, heavy: bool, item: dict, pos=None) -> bool:
        row = news_mod.SHAKE_HEAVY if heavy else news_mod.SHAKE_LIGHT
        try:
            self._sandbox_op('vfx', row, pname)
        except RuntimeError:
            return False
        self._cue_log(kind='tremor', player=pname, row=row, id=item.get('id'), zone=self.zone.zone_id)
        self._roar_at(pname, item, 'heavy' if heavy else 'light', pos)
        return True

    def _roar_at(self, pname: str, item: dict, how: str, pos) -> bool:
        """The tremor's sound, at the player's feet (GUIDE-4 #269). An engine without the op just stays quiet."""
        sound = news_mod.sound_for(item, how)
        try:
            x, y, z = (float(v) for v in (pos or ())[:3])
        except (TypeError, ValueError):
            return False
        if not sound:
            return False
        try:
            self._sandbox_op('sound', sound[0], f'{x:.2f}', f'{y:.2f}', f'{z:.2f}', f'{news_mod.SOUND_REACH_M:g}',
                             sound[1])
        except RuntimeError:
            return False
        self._cue_log(kind='siren' if sound[0] == news_mod.SIREN_SOUND else 'roar', player=pname, sound=sound[0],
                      loudness=sound[1], id=item.get('id'), zone=self.zone.zone_id)
        return True

    def _news_remark(self, speaker: dict) -> str:
        """An overheard line about the leading event here, short enough to show above a local's head."""
        zid = self.zone.zone_id
        lead = news_mod.lead_item(self._news().felt_in(zid, self._news_clock()), zid)
        if not lead:
            return ''
        said = [r for r in (lead.get('remarks') or ()) if r]
        pos = (speaker or {}).get('pos')
        # Where a boss walks this very zone, half the time a local points the way; the model's words don't know it.
        point = (lead.get('kind') == 'boss' and news_mod.reach(lead, zid) == 'here' and lead.get('pos')
                 and self.rng.random() < 0.5)
        if said and not point:
            line = said[self.rng.randrange(len(said))]
        else:
            said = []
            line = news_mod.fallback_bark(lead, zid, self.rng, from_pos=pos)
        self._cue_log(kind='remark', id=lead.get('id'), zone=zid, speaker=(speaker or {}).get('name'), line=line,
                      source='model' if said else 'fallback')
        return line

    def _news_fact_for_talk(self, from_pos=None) -> str:
        zid = self.zone.zone_id
        lead = news_mod.lead_item(self._news().felt_in(zid, self._news_clock()), zid)
        return news_mod.talk_fact(lead, zid, from_pos) if lead else ''

    # --- comlink calls ---

    def _event_contact(self) -> str:
        """Someone on this planet who would call: the greeter here or at the planet's spaceport."""
        from .. import area_card as area_mod
        from .. import sandbox as sandbox_mod
        for zid in (self.zone.zone_id, sandbox_mod.PLANET_SPACEPORT.get(self.zone.planet)):
            g = area_mod.GREETERS.get(zid or '')
            if g:
                return g['name']
        return 'Port Control'

    def _maybe_event_call(self, pname: str, client: dict, item: dict, now: float) -> bool:
        if admission.service_blocked(self, pname) or item.get('phase') in END_PHASES:
            return False
        if item.get('zone_id') != self.zone.zone_id:
            lvl = self._effective_level(client) if hasattr(self, '_effective_level') else 1
            gm = str(getattr(getattr(self, 'config', None), 'galaxy_mode', 'k1') or 'k1')
            if not leads_mod.zone_reachable(item.get('zone_id'), lvl, gm):
                return False                   # nobody sends a player somewhere beyond their reach
        prec = self._ensure_player(pname)
        heard = prec.get('news_calls') if isinstance(prec.get('news_calls'), dict) else {}
        here = item.get('zone_id') == self.zone.zone_id and bool(item.get('pos'))
        key = f"{item['id']}@here" if here else item['id']
        if key in heard:
            return False
        # A player who was called about it elsewhere and has now arrived gets a short follow-up saying which way.
        guide_in = here and item['id'] in heard
        seen = getattr(self, '_news_first_seen', None)
        if seen is None:
            seen = self._news_first_seen = {}
        if now - seen.setdefault(pname, now) < (HERE_SETTLE_SEC if guide_in else CALL_SETTLE_SEC):
            return False
        due = getattr(self, '_news_call_due', None)
        if due is None:
            due = self._news_call_due = {}
        k = (pname, key)
        if k not in due:
            due[k] = now + (self.rng.uniform(2.0, 6.0) if guide_in else self.rng.uniform(*CALL_DELAY_SEC))
            return False
        wall = self._news_clock()
        if now < due[k] or (not guide_in and wall - float(prec.get('news_call_at') or 0.0) < EVENT_CALL_GAP_SEC):
            return False
        due.pop(k, None)
        prec = self._ensure_player(pname, mark_dirty=True)
        heard = dict(heard, **{key: round(wall, 1)})
        if here:
            heard.setdefault(item['id'], round(wall, 1))
        prec['news_calls'] = dict(sorted(heard.items(), key=lambda kv: kv[1])[-40:])
        prec['news_call_at'] = round(wall, 1)
        self._send_event_call(pname, client, item)
        return True

    def _send_event_call(self, pname: str, client: dict, item: dict) -> None:
        contact = self._event_contact()
        who = short_name(contact) or contact
        route = leads_mod.route_words(self.zone.zone_id, item.get('zone_id'))
        ppos = (client.get('guest') or {}).get('position')
        first_step = ''
        if hasattr(self, '_first_step_words'):
            first_step = self._first_step_words(route, ppos)
        here = ''
        if item.get('zone_id') == self.zone.zone_id and item.get('pos') and ppos:
            from .. import area_card as area_mod
            here = area_mod.direction_words(ppos, item.get('pos'))
        fallback_line = news_mod.fallback_call(item, pname, who, route, first_step, here)
        fallback = dict(spoken=fallback_line, source='fallback')

        def _emit(res, pn=pname, ge=client, it=dict(item), fl=fallback_line, rt=route, w=who, hw=here):
            res = res if isinstance(res, dict) else {}
            ways = self._way_names() if hasattr(self, '_way_names') else ()
            line, used = news_mod.accept_call(str(res.get('spoken') or ''), it, fl, rt, ways, hw)
            prefix = f"[Comlink - {w}] "
            budget = min(story_mod.CHAT_WIRE_MAX_CHARS - len(prefix),
                         story_mod.CHAT_WIRE_MAX_BYTES - len(prefix.encode('utf-8')))
            said = []
            for part in leads_mod.split_for_chat(line, budget):
                body = story_mod._clip_chat(part, budget, budget)
                self._say_private(pn, ge, prefix + body)
                said.append(prefix + body)
            self._cue_log(kind='call', player=pn, id=it.get('id'), zone=self.zone.zone_id,
                          source=str(res.get('source') or 'fallback') if used else 'fallback',
                          model=str(res.get('model') or '') if used else '', line=' '.join(said))

        router = getattr(self, 'ai_router', None)
        if (router is not None and getattr(router, 'has_live_backend', lambda: False)()
                and hasattr(router, 'voice_news') and hasattr(router, 'submit_async')
                and not str(item.get('id') or '').startswith('freight:')):
            packet = dict(mode='call', kind=item['kind'], phase=item['phase'], what=item['what'], place=item['place'],
                          planet=item['planet'], name=item.get('name'), route=route, first_step=first_step,
                          here=here, contact=contact, player=pname)
            queued, _status = router.submit_async(
                f"newscall:{pname}:{item['id']}", 'npc:news',
                lambda p=packet, fb=fallback: router.voice_news(p, fallback=fb), _emit,
                fallback=fallback, timeout_sec=28.0, bypass_cooldown=True)
            if queued:
                return
        _emit(fallback)
