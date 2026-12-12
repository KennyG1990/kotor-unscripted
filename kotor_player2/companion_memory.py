"""Companion memory. Methods share the active Controller instance."""
from . import interject
from . import party_views
from . import retire, savepoints
from .persona import SINCE_MOST, body_line
from .player2 import EMBED_MODEL, Player2Error
from .recall import VectorIndex, label, remember_for, unit
from .timeline import Timeline, what_happened
from .record import Record, planet_of
from .witness import Witness
from .companion_rules import (
    BODY_TAG, EVIDENCE_CHARS, EVIDENCE_LINES, KNOWN_CHARS, KNOWN_LINES, KNOWN_LINE_CHARS, KNOWN_PEOPLE,
    SINCE_KINDS, SINCE_LOOK,
)


# Memory

def _where(self):
    """(module, place name) where they are now, by the game, for keeping with what is said; (None, '') unknown."""
    spot=getattr(self.bridge,'last_place',None) or {}
    module=spot.get('module') or (self.state.get('context') or {}).get('module')
    place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or module or '')) if x)
    return (module,place) if module else (None,'')


def _memory(self):
    """The companion's record of the journey, opened on first use beside its profile."""
    with self.lock:
        if self.record is None:
            path=self.profile.path
            self.record=Record(path.with_name(path.stem+'.record.sqlite'))
            self.witness=Witness(self.record,self.profile.snapshot()['name'])
        return self.record


def close_memory(self):
    with self.lock:
        if self.record is not None:
            self.record.close()
            self.record=self.witness=None
            self.vector_index=VectorIndex()
        if self.timeline is not None:
            self.profile.timeline=None
            self.timeline.close()
            self.timeline=None


# Where the game stands in the journey (timeline.py): a save loaded finds them as they were when it was made

def _timeline(self):
    with self.lock:
        if self.timeline is None:
            path=self.profile.path
            self.timeline=Timeline(path.with_name(path.stem+'.timeline.sqlite'))
            self.profile.timeline=self.timeline
        return self.timeline


def _journey(self,now):
    """Each time the game says where it stands (its own count of seconds played, and the mark its save carries
        when the engine keeps one): if that is not where they were, they are put back to how that point of the
        journey can see them. True when it was not."""
    place=getattr(self.bridge,'last_place',None)
    played=place.get('playedSeconds') if isinstance(place,dict) else None
    if type(played) is not int or not place.get('module',True) or self.journey_turning:
        return False   # the game cannot say, or no game is in play (its menu counts no seconds: that is not a new game)
    precise = type(place.get('loadSerial')) is int
    try:
        record,timeline=self._memory(),self._timeline()
        tag=place.get('tag') if isinstance(place.get('tag'),str) and not self.mark_refused else None
        raw_tag=tag
        if not precise and '.s' in (place.get('tag') or ''):
            self.savepoint_blocked = True
            raise ValueError('This save needs the companion snapshot engine')
        if precise and raw_tag is None:
            raise ValueError('The host has not reported a companion mark')
        point = None
        if self.company is not None and tag is not None:
            self.company.join(self.profile.snapshot()['name'],self)
            if not precise:
                tag=self.company.own_mark(self.profile.snapshot()['name'],raw_tag)
        if precise:
            tag = savepoints.own(raw_tag, record.store_id(), self.company is not None)
        player=place.get('player') if isinstance(place.get('player'),str) else None
        whose=record.player()
        if tag and tag.startswith(record.store_id() + '.s'):
            active = savepoints.identity(self, place, tag)
            if active != getattr(self, 'active_savepoint', None):
                point = savepoints.resolve(record, timeline, tag, played)
                happened, branch = 'load', point.branch
            else:
                happened, branch = 'on', None
        else:
            happened,branch=what_happened(played,record.last_played,tag,(record.store_id(),record.branch),record.known,
                                          record.tagged(),other_player=bool(player and whose and player!=whose))
        if happened!='on':
            # Seen in a hidden game, 2026-11-14: coming back in looks at where the game stands as well, found the
            # save's old mark still there, and turned the journey a second time. One turn at a time.
            self.journey_turning=True
            try:
                self._journey_turn(happened,branch,played,now,point=point)
                if precise:
                    self.active_savepoint = savepoints.identity(self, place, tag)
                    self.body_seen = None
            finally:
                self.journey_turning=False
        record.player(player)   # whose journey it is, kept the first time it is known
        record.note_played(played)
        self.profile.place(record.branch,played)
        self.profile._keep()   # as they are at this second, if that differs from what was last kept
        if precise:
            self._keep_body(played)
            savepoints.synchronize(self, place)
            self.savepoint_blocked = False
            return happened != 'on'
        mark=record.store_id()+'.'+str(record.branch)
        if raw_tag is not None and tag!=mark:
            # The save the player makes next carries this, so that loading it says which branch it was made on.
            full=mark if self.company is None else self.company.compose_mark(self.profile.snapshot()['name'],mark,raw_tag)
            if getattr(self.bridge,'mark_save',lambda value:False)(full):
                record.tagged(now=True)
            else:
                self.mark_refused=True
        self._keep_body(played)
        self.savepoint_blocked = False
        return happened!='on'
    except Exception as error:
        self._set(memory='Their place in the journey could not be kept: '+str(error)[:160])
        if precise or self.savepoint_blocked:
            self.savepoint_blocked = True
            return True  # do not witness events against the previous save
        return False


def _journey_turn(self,happened,branch,played,now,*,point=None):
    """The game stands somewhere else in the journey: an earlier or another save was loaded (or it came back
        from a crash at its last save), or a new game was begun. Their record goes on from that point on a branch of
        its own, and everything else about them is as that point can see it."""
    record,timeline=self.record,self.timeline
    before=self.profile.snapshot()
    found=body=None
    if happened=='new':
        record.new_journey()
    elif point is not None:
        record.fork(branch, played, last_entry=point.last_entry)
        found, body = point.state, point.body
    else:
        record.fork(branch,played)
        lineage=record.lineage()
        found,body=timeline.at(lineage,played),timeline.body_at(lineage,played)
    again=False
    if (not found or not found[0].get('sheet')) and happened=='load':   # nothing kept from then, or kept as nobody yet
        # The game stands before they existed on this journey. The owner's ruling, 2026-11-14: the same person
        # comes back ("the player expects Dessa to walk in, she is now tied to the save file"): they are as
        # they were when they first existed, and meet their partner again.
        whole=record.journey_branches()
        first=timeline.first_person(whole)
        if first:
            found,again=(first[0],played),True
            body=timeline.first_body(whole,first[0].get('name'))
        else:
            # Nothing of them was ever kept on this journey (it is older than this keeping): they cannot be put
            # back, and are left as they are rather than made nobody.
            self.profile.place(record.branch,played)
            self._journey_reset()
            self._set(error='',last_action='The game stands at an earlier point; nothing of them was kept from then, so they are as they were.')
            return
    self._journey_reset()
    self.profile.place(record.branch,played)
    after=self.profile.restore(found[0] if found else None,played-found[1] if found else 0)
    self.task=after.get('task')
    if self.witness:
        self.witness.own_name=after['name']
    self._body_back(before,after,body)
    if after.get('sheet'):
        # How things stand between them now is where the telling starts from: being put back is not something
        # that happened between the two.
        self.bond_shown=self._bond_now(after)
        self._tell(after['name']+(' is with you again, as on the day you met.' if again else
                                  ' is as they were at this point of the journey.'))
        self._set(error='',last_action='The game stands at another point of the journey: they are as they were then.')
    else:
        self._set(error='',last_action='A new journey, or a point before anyone travelled with you: nobody is with you yet.')


def _journey_reset(self):
    """What they had in hand belonged to where the game stood before: nothing of it carries over."""
    self.epoch+=1
    self.pending=None
    self._thinking_noticed=False
    self._set(busy=False)
    self._talk_over()
    self.recent_talk_labels=[]
    self._known_partner=''
    if self.witness:
        self.witness.reset()
    self.vector_index=VectorIndex()
    self.unanswered.clear()
    self.plan,self.step=[],None
    self.goal_due=self.goal_seen=self.goal_quiet_from=self.told_pending=None
    self.goal_to_say=[]
    self.refusals=[]
    self.post_turns=[]
    self.bond_shown,self.to_tell=None,[]
    self.fight_seen=self.heard_seen=self.found_seen=self.found_to_raise=self.found_pending=None
    self.partner_stood=self.ask_read=self.life_pending=None
    self.diary_pending=self.diary_last=None
    self.party_view_pending=None
    self.conviction_pending=None
    self.bench_session=None
    self.trade_session=None
    self.loyalty_pending=None
    self.interject_state=interject.new_state()
    self.letter_pending=None
    self.quest_due=self.quest_pending=self.change_pending=self.change_again=self.quest_again=None
    self.favour_due=0


def _body_file(self,name):
    find=getattr(self.bridge,'body_file',None)
    return find(name) if find and name else None


def _keep_body(self,played):
    """Their own character, as the game keeps it for them beside their engine, is kept whenever it has changed."""
    profile=self.profile.snapshot()
    file=self._body_file(profile['name']) if profile.get('sheet') else None
    if not file or not file.is_file():
        return
    stat=file.stat()
    seen=(profile['name'],stat.st_mtime_ns,stat.st_size)  # the clock alone can read the same for two writes close together
    if seen!=self.body_seen:
        self.timeline.keep_body(self.record.branch,played,profile['name'],file.read_bytes())
        self.body_seen=seen


def _body_back(self,before,after,body):
    """Their character in the game is put back as well, when it is not what that point of the journey had: they
        step out, the file the game keeps for them is put back, and they come in again."""
    here=bool(after.get('sheet'))
    file=self._body_file(after['name']) if here else None
    now_bytes=file.read_bytes() if file and file.is_file() else None
    back=here and body is not None and body[0]==after['name'] and body[1]!=now_bytes
    same=here and bool(before.get('sheet')) and before['name']==after['name']
    if same and not back:
        return
    was_in=bool(self.bridge.guest) or self.out_for_journey
    if self.bridge.guest:
        self.bridge.leave()
    self.out_for_journey=was_in and not here   # nobody is with the player at this point: whoever was has stepped out
    if back:
        file.parent.mkdir(parents=True,exist_ok=True)
        fresh=file.with_name(file.name+'.back')
        fresh.write_bytes(body[1])
        fresh.replace(file)
        self.body_seen=None
        # A game still running keeps its own copy of them and would hand it back: it is asked to let go of it,
        # and then takes the character they bring.
        getattr(self.bridge,'forget_seat',lambda name:None)(after['name'])
    if was_in and here and self.state['mode']!='off':
        try:
            self._handle('connect',None)
        except Exception as error:
            self._set(error='They could not come back in: '+str(error)[:160])


def _retire_memory(self):
    """A new person starts with no memories. The old record is set aside, never deleted."""
    self.retired_store = self.record.store_id() if self.record else None
    self.close_memory()
    path=self.profile.path.with_name(self.profile.path.stem+'.record.sqlite')
    retire.rename_archived(path,'retired')


def _archive_timeline(self):
    """Set aside the retired companion's timeline db on disk without deleting it."""
    self.close_memory()
    tpath=self.profile.path.with_name(self.profile.path.stem+'.timeline.sqlite')
    retire.rename_archived(tpath,'archived')


def _sync_host_journey_mark(self,departed_name='',*,only_if_marked=False):
    """Anchor the active record/timeline at the running host's current clock and update `companiontag`."""
    if not self.bridge.host or not hasattr(self.bridge,'where_in_journey'):
        return
    cur_place=self.bridge.where_in_journey()
    if not isinstance(cur_place,dict) or type(cur_place.get('playedSeconds')) is not int:
        return
    raw_tag=cur_place.get('tag') if isinstance(cur_place.get('tag'),str) else ''
    if only_if_marked and not raw_tag:
        return
    played_now=cur_place['playedSeconds']
    rec,tl=self._memory(),self._timeline()
    rec.player(cur_place.get('player') if isinstance(cur_place.get('player'),str) else None)
    rec.note_played(played_now)
    self.profile.place(rec.branch,played_now)
    self.profile._keep()
    if type(cur_place.get('loadSerial')) is int and isinstance(cur_place.get('tag'), str):
        self._keep_body(played_now)
        savepoints.synchronize(self, cur_place, departing=bool(departed_name))
        return
    if self.company is not None and departed_name:
        raw_tag=self.company.drop_mark(departed_name,raw_tag)
    snap=self.profile.snapshot()
    mark=rec.store_id()+'.'+str(rec.branch)
    if self.company is not None:
        full=self.company.compose_mark(snap['name'],mark,raw_tag) if snap.get('sheet') else (raw_tag or mark)
    else:
        full=mark
    if getattr(self.bridge,'mark_save',lambda v:False)(full):
        rec.tagged(now=True)


def _memory_line(self):
    count=self.record.count() if self.record is not None else 0
    if not count:
        return 'Nothing remembered yet.'
    hours=(self.record.last_played or 0)/3600.0
    line=f'Remembers {count} things'+(f' over {hours:.1f} hours of play.' if hours>=0.1 else '.')
    return line+(f' The last reply drew on {self.last_recalled} of them.' if self.last_recalled else '')


def _witness(self,context):
    """Write what just happened into the record. A memory fault never stops the companion."""
    host=getattr(self.bridge,'last_host_state',None)
    # A scene of the game's own takes their body away for as long as it plays, and they are still there for it:
    # what is said in it is heard, so long as their game is in the same place as their partner's. Seen in hidden
    # games, 2026-11-19: Trask's last words went unheard by every companion; with the scene and his lesson playing
    # one after another, their body was away nearly the whole time, and by the time it came back the game's log
    # of the last twelve lines had moved past what he said. A scene longer than twelve lines loses the same way.
    here=context.get('connected') or (bool(context.get('module')) and context.get('module')==(host or {}).get('module'))
    if not host or not here:
        return
    try:
        self._memory()
        own=(context.get('own') or {}).get('id')
        # What is said between the player and the companion itself is kept as their own conversation.
        self.witness.muted=bool(self.talk)
        if self.witness.see(host,getattr(self.bridge,'last_place',None),own_id=own):
            self._set(memory=self._memory_line())
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _spot_bodies(self,context):
    """Notice any body newly lying near them on each look before the game clears it away, keeping the name a
        creature had while alive when death renames it 'Remains'."""
    if not context.get('connected'):
        return
    module=context.get('module')
    if module is not None and module!=getattr(self,'body_module',module):
        self.fresh_bodies=[]
    if module is not None:
        self.body_module=module
    live=getattr(self,'live_names',None)
    if live is None:
        self.live_names=live={}
    if len(live)>400:
        live.clear()
    for x in context.get('nearby') or []:
        if x.get('type','creature')=='creature' and not x.get('dead') and x.get('name') and x.get('name')!='Remains':
            live[x.get('id')]=x['name']
    fresh=getattr(self,'fresh_bodies',None)
    if fresh is None:
        self.fresh_bodies=fresh=[]
    dead_creatures=[x for x in (context.get('nearby') or []) if x.get('dead') and x.get('type','creature')=='creature']
    for body in (x for x in context.get('nearby') or [] if (x.get('dead') and x.get('type','creature')=='creature')
                 or (x.get('type')=='placeable' and x.get('tag')==BODY_TAG)):
        if body.get('id') not in self.bodies_seen:
            self.bodies_seen.add(body.get('id'))
            if body.get('type')=='placeable' and body.get('tag')==BODY_TAG and dead_creatures:
                continue
            real=live.get(body.get('id')) if body.get('name') in (None,'','Remains') else None
            fresh.append(body_line(dict(body,name=real) if real else body))


def _since_they_spoke(self,record,context):
    """What has happened around them since they last answered their partner, newest last: what was said near
        them, a fight, someone falling, a place reached; and any body newly lying near them. It goes with the
        player's line (persona.since_note), so that it is on their mind when they answer."""
    newest=record.select(kinds=SINCE_KINDS,limit=SINCE_LOOK)
    mg_notes=[e for e in record.select(kinds=('noted',),limit=6) if (e.get('source') or {}).get('minigame')]
    mark=self.spoke_mark
    self.spoke_mark=max([e['id'] for e in newest+mg_notes]+[mark or 0])
    fresh=[e for e in reversed(newest) if mark is not None and e['id']>mark]
    lines=[e['text'] for e in fresh]+[e['text'] for e in reversed(mg_notes) if mark is not None and e['id']>mark]
    self._spot_bodies(dict(context,connected=True))
    bodies=list(getattr(self,'fresh_bodies',()) or ())
    if hasattr(self,'fresh_bodies'):
        self.fresh_bodies=[]
    lines.extend(bodies)
    # A place reached stays in the note however much was said there after (seen 2026-11-19 on gpt-oss-120b: four
    # lines of a stranger's talk pushed "Arrived at Tatooine - Dune Sea" out, and asked what was around them they
    # described the place before, word for word). It comes first, as it came first.
    arrived=[e['text'] for e in fresh if e['kind']=='arrival'][-1:]
    if arrived and len(lines)>SINCE_MOST:
        rest=[x for x in lines if x!=arrived[0]]
        lines=arrived+rest[-(SINCE_MOST-1):]
    return lines


def _add_known(self,memory,record,context,named,now):
    try:
        memory['known']=self._known(record,context,named,now)
    except Exception:
        pass  # who they know is help, never a reason not to answer


def _known(self,record,context,named,now):
    """Who-you-know (compiler.py stage 3; SPEC-912 5.1: eligible, informed and believed are different things): for
        each person around them who is not travelling with them, each person the line names, and any travelling party
        member of whom their record holds witnessed words or an earned view, what their record holds of them, newest
        first, each with how they know it; or that it holds nothing. [(name, [lines])], at most KNOWN_PEOPLE people."""
    self_and_leader={(context.get('leader') or {}).get('name'),(context.get('own') or {}).get('name')}
    with_you=[p for p in (context.get('party_with_you') or []) if p and p not in self_and_leader]
    with_you_set=set(with_you)
    named_set={' '.join(str(n or '').split()) for n in (named or [])}
    around=[x.get('name') for x in context.get('nearby') or []
            if x.get('type','creature')=='creature' and not x.get('dead') and x.get('name')]
    people=[]
    for name in list(named)+[a for a in around if a not in with_you_set]+with_you:
        name=' '.join(str(name or '').split())
        if name and name not in self_and_leader and name not in people and name==name.strip() and name!=name.lower():
            people.append(name)
    known,used=[],0
    for name in people:
        if len(known)>=KNOWN_PEOPLE:
            break
        if name in with_you_set:
            entries=party_views.about_member(record,name,limit=KNOWN_LINES)
            if not entries and name not in named_set:
                continue
            if not entries:
                entries=[e for e in record.about(name,limit=1) if e.get('kind')=='party']
        else:
            entries=record.about(name,limit=KNOWN_LINES)
        lines=[]
        for entry in entries:
            line=label(entry,now)
            line=line if len(line)<=KNOWN_LINE_CHARS else line[:KNOWN_LINE_CHARS-1].rstrip()+'…'
            if used+len(line)>KNOWN_CHARS:
                break
            used+=len(line)
            lines.append(line)
        known.append((name,lines))
    return known


def _evidenced(self,call,profile,situation,*args,**kwargs):
    """A life call with what in their record bears on its own situation (compiler.py, stage 2b; SPEC-912 9.1: the
        query is the whole situation, not the last few lines). Recalled here, on the worker thread, by words and, with
        their memory set to full, by meaning; a fault or nothing found leaves the call as it was."""
    try:
        lines=self._evidence(profile,situation,getattr(getattr(call,'__self__',None),'embed',None))
    except Exception:
        lines=[]
    return call(dict(profile,_evidence=lines) if lines else profile,*args,**kwargs)


def _evidence(self,profile,situation,embed=None):
    """Up to EVIDENCE_LINES lines of their record that bear on the situation, each with how they know it, leaving
        out what the call is already shown."""
    mode=profile.get('long_memory','full')
    said=[situation] if isinstance(situation,str) else [str(x) for x in situation or []]
    query=' '.join(' '.join(said).split())[:1200]
    if mode=='off' or not query:
        return []
    record=self._memory()
    now=int(profile.get('played') or 0)
    try:
        got=remember_for(record,query,now,mode=mode,embed=embed if mode=='full' else None,model=EMBED_MODEL,
                         index=self.vector_index,limit=EVIDENCE_LINES,budget=EVIDENCE_CHARS)
    except (Player2Error,AttributeError):
        # Meaning search needs Player2; words alone still work without it.
        got=remember_for(record,query,now,mode='keyword' if mode=='full' else mode,limit=EVIDENCE_LINES,
                         budget=EVIDENCE_CHARS)
    shown=[' '.join(x.split()) for x in said if len(x.strip())>15]
    return [line for line in got['recalled'] if not any(s in ' '.join(line.split()) for s in shown)]


def _remember_turn(self,message,decision):
    """What was said goes into the record word for word, with what the companion noted."""
    try:
        record=self._memory()
        module=self.state['context'].get('module') or ''
        area=(getattr(self.bridge,'last_place',None) or {}).get('areaName') or ''
        if not message.startswith('['):
            record.append('said_player','"'+message[:900]+'"',how='told',module=module,area=area)
        record.append('said_self','"'+decision['reply']+'"',how='said',module=module,area=area)
        for fact in decision['remember']:
            record.append('noted',fact,how='concluded',module=module,area=area)
        self._set(memory=self._memory_line())
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _index(self,now):
    """Keep the search-by-meaning index up with the record, a batch at a time, in the background."""
    if self.index_pending and self.index_pending.done():
        future,self.index_pending=self.index_pending,None
        try:
            future.result()
        except Exception as error:
            self._set(memory='Memory search by meaning is unavailable: '+str(error)[:120])
    if (self.index_pending or self.record is None or self.state['mode']!='player2' or now-self.last_index<20):
        return
    profile=self.profile.snapshot()
    if profile.get('long_memory','full')!='full' or not profile['game_client_id']:
        return
    self.last_index=now
    client=self.client_factory(profile['game_client_id'])
    self.index_pending=self.memory_executor.submit(self._index_batch,client,self.record)


@staticmethod
def _index_batch(client,record):
    waiting=record.without_vectors(EMBED_MODEL,64)
    if not waiting:
        return 0
    vectors=client.embed([w['text'] for w in waiting])
    record.store_vectors(EMBED_MODEL,len(vectors[0]),{w['id']:unit(v).tobytes() for w,v in zip(waiting,vectors)})
    return len(waiting)
