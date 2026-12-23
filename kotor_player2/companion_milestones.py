"""Companion milestones. Methods share the active Controller instance."""
import time
from . import jedi
from . import letters
from . import pack_ui
from . import retire
from . import scout
from .persona import remember_past
from .companion_rules import (
    HAND_BACK_SECONDS,
)


# Jedi sensitivity & training arc (jedi.py / KCP-67)

def _maybe_jedi_sign(self,context):
    """Record rare unlabelled sign moments for Force-sensitive companions only (never mentions Force/Jedi)."""
    prof=self.profile.snapshot()
    if not prof.get('sheet') or jedi.companion_has_jedi_class(context.get('own_sheet')):
        self.jedi_was_fighting=bool(context.get('fighting'))
        return
    fighting_now=bool(context.get('fighting'))
    just_fought=self.jedi_was_fighting and not fighting_now
    self.jedi_was_fighting=fighting_now
    is_sens=self.profile.jedi_sensitive(rng=self.jedi_rng,sensitive=self.life_roll)
    if not is_sens:
        return
    seen_signs,last_played=self.profile.jedi_sign_state()
    played=int(float(prof.get('played') or 0))
    mod=str(context.get('module') or '')
    sign,skey=jedi.maybe_sign(True,seen_signs,'arrival',played=played,last_sign_played=last_played,module=mod)
    if not sign and just_fought:
        own=context.get('own') or {}
        hp,mhp=own.get('hp'),own.get('maxhp')
        if type(hp) is int and type(mhp) is int and mhp>0 and 0<hp<=max(1,int(mhp*0.25)):
            sign,skey=jedi.maybe_sign(True,seen_signs,'near_death',played=played,last_sign_played=last_played,module=mod)
    if sign and skey:
        self.profile.note_jedi_sign(skey)
        try:
            self._memory().append('noted',sign,how='lived',module=mod)
        except Exception:
            pass


def _start_jedi_lesson(self,context):
    """Start a conversation-screen Force test or lesson."""
    if self.pending:
        return
    prof=self.profile.snapshot()
    place=getattr(self.bridge,'last_place',None) or {}
    own=context.get('own_sheet')
    if not jedi.can_offer_lesson(prof,own,place):
        self._talk_over()
        return
    _,line=jedi.lesson_row(prof)
    partner=self._partner_name()
    teacher=jedi.player_jedi_level(place)
    client=self.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

    def ask():
        if client is not None and hasattr(client,'jedi_lesson'):
            return client.jedi_lesson(prof,own=own,partner=partner,teacher_jedi_level=teacher)
        trust=int(((prof.get('bond') or {}).get('trust')) if isinstance(prof.get('bond'),dict) else 25)
        willing=trust>=jedi.HARD_REFUSE_TRUST
        return dict(willing=willing,
                    reply='All right. Show me what to listen for.' if willing else 'Not a chance. Stay out of my head.',
                    thought='')

    self.talk=dict(phase='answering')
    future=self.executor.submit(ask)
    self.pending=(future,self.epoch,('jedi_lesson',dict(line=line,context=dict(context))))
    self.last_think=time.monotonic()
    self._set(busy=True,error='',last_action='Testing whether they can feel the Force.')


def _finish_jedi_lesson(self,future,epoch,meta):
    if epoch!=self.epoch or self.state['mode']!='player2':
        self._talk_over()
        return
    try:
        ans=future.result()
    except Exception as error:
        self._talk_over()
        self._set(last_action='The Force lesson could not be completed: '+str(error)[:120])
        return
    prof=self.profile.snapshot()
    ctx=meta.get('context') or self.state.get('context') or {}
    own=ctx.get('own_sheet') or (self.state.get('context') or {}).get('own_sheet')
    place=getattr(self.bridge,'last_place',None) or {}
    is_sens=self.profile.jedi_sensitive(rng=self.jedi_rng,sensitive=self.life_roll)
    new_state,outcome=jedi.resolve_lesson(
        prof.get('jedi'),
        willing=bool(ans.get('willing')),
        is_sensitive=is_sens,
        level=jedi.companion_level(own,prof),
        wisdom_score=jedi.wisdom_score_of(own),
        teacher_jedi_level=jedi.player_jedi_level(place),
        rng=self.jedi_rng,
    )
    self.profile.set_jedi_state(new_state)
    inner=dict(thought=ans['thought'],landed='unmoved',trust='same') if ans.get('thought') else None
    self.profile.record_turn(meta.get('line') or jedi.LESSON_SAID,ans['reply'],[],None,inner,where=self._where())
    screen_note,rec_note,bar_note=jedi.outcome_lines(prof['name'],self._partner_name(),outcome)
    try:
        self._memory().append('noted',rec_note,how='saw',module=ctx.get('module') or '')
    except Exception:
        pass
    self._tell(bar_note)
    self._set(last_action=rec_note,error='')
    shown=ans['reply']+(' '+screen_note if screen_note else '')
    last_opts=(getattr(self,'talk_last',None) or ('',[]))[1]
    if self.talk and self.talk.get('phase')=='answering' and self._show_exchange(shown,last_opts,inner=inner,spoken=ans['reply']):
        return
    if self.bridge.guest:
        self._say(shown,inner=inner)


# Safe-hub parting ways & Past Companions Gallery (retire.py / F8)

def _start_part_ways(self,context):
    """Begin confirmed safe-hub parting ways on the worker pool without blocking `tick()`."""
    self.talk=None
    self.talk_last=None
    self.recent_talk_labels=[]
    if hasattr(self.bridge,'talk_close'):
        try:
            self.bridge.talk_close()
        except Exception:
            pass
    if self.pending:
        return
    prof=self.profile.snapshot()
    place=getattr(self.bridge,'last_place',None) or {}
    if not retire.can_part_ways(prof,context,place):
        self._set(last_action='You can only part ways in a safe port or aboard the Ebon Hawk, out of combat.')
        return
    partner=self._partner_name()
    _,place_name=self._where()
    client=self.client_factory(prof['game_client_id']) if prof.get('game_client_id') else None

    def ask():
        fwell=None
        if self.state['mode']=='player2' and client is not None and hasattr(client,'part_ways_farewell'):
            try:
                fwell=client.part_ways_farewell(prof,partner=partner,place_name=place_name)
            except Exception:
                fwell=None
        if not fwell:
            fwell=retire.fallback_farewell(prof,partner=partner,place_name=place_name)
        note=None
        if 'farewell' not in (prof.get('letters_sent') or ()):
            if self.state['mode']=='player2' and client is not None and hasattr(client,'write_letter'):
                try:
                    note=client.write_letter(prof,partner=partner,occasion=letters.farewell_occasion(partner))
                except Exception:
                    note=None
            if note is None:
                note=letters.fallback_letter(prof,'farewell',partner=partner)
        return dict(farewell=fwell,letter=note)

    future=self.executor.submit(ask)
    self.pending=(future,self.epoch,('part_ways',dict(context=dict(context or {}),place=dict(place or {}))))
    self.last_think=time.monotonic()
    self._set(busy=True,error='',last_action='Parting ways with '+prof['name']+'...')


def _finish_part_ways(self,future,epoch,meta):
    if epoch!=self.epoch:
        return
    try:
        res_pw=future.result()
    except Exception:
        res_pw=None
    if isinstance(res_pw,dict):
        farewell=res_pw.get('farewell') or retire.fallback_farewell(self.profile.snapshot(),partner=self._partner_name())
        farewell_note=res_pw.get('letter')
    else:
        farewell=res_pw or retire.fallback_farewell(self.profile.snapshot(),partner=self._partner_name())
        farewell_note=None
    prof=self.profile.snapshot()
    if not prof.get('sheet'):
        return
    cur_ctx=self.state.get('context') or meta.get('context') or {}
    place=getattr(self.bridge,'last_place',None) or meta.get('place') or {}
    if cur_ctx.get('fighting'):
        self._set(last_action='Cannot part ways while a fight is under way.')
        return
    old_name=prof['name']
    own_sheet=cur_ctx.get('own_sheet') or getattr(self.bridge,'own_sheet',None) or self.own_seen
    if farewell_note and getattr(self.bridge,'host',None) and hasattr(self.bridge,'write_datapad'):
        try:
            letters.deliver_letter(self,'farewell',farewell_note,module=cur_ctx.get('module') or '')
        except Exception:
            pass
    if farewell and self.bridge.guest:
        try:
            self._say(farewell)
        except Exception:
            pass
    returned_items=[]
    if self.bridge.guest and hasattr(self.bridge,'hand_back'):
        try:
            gear=self.bridge.gear() or self.state.get('gear') or {}
        except Exception:
            gear=self.state.get('gear') or {}
        self.armed_after=max(getattr(self,'armed_after',0),time.monotonic()+HAND_BACK_SECONDS)
        for item in retire.loaned_items_to_return(prof,gear):
            try:
                self.bridge.hand_back(item['tpl'])
                returned_items.append(item['name'])
            except Exception:
                pass
    try:
        remember_past(self.profile.path.parent,prof['sheet'])
    except Exception:
        pass
    retire.archive_companion(
        self.profile.path.parent,
        prof,
        own_sheet=own_sheet,
        place=place,
        context=cur_ctx,
        farewell=farewell,
        returned_items=returned_items,
        epilogue_data=getattr(self,'_latest_epilogue',None),
    )
    self._quest_journal_stamp=None
    self._epilogue_staged_for=None
    self._latest_epilogue=None
    if hasattr(self.bridge,'talk_close'):
        try:
            self.bridge.talk_close()
        except Exception:
            pass
    self.bridge.leave()
    if hasattr(self.bridge,'forget_seat'):
        self.bridge.forget_seat(old_name)
    bfile=self._body_file(old_name)
    if bfile is not None and bfile.exists():
        try:
            retire.rename_archived(bfile,'retired')
        except OSError:
            pass
    if self.company is not None:
        self.company.depart(old_name)
    self._retire_memory()
    self._archive_timeline()
    self.profile.restore(None)
    self._journey_reset()
    self.making=None
    self.out_for_journey=False
    self.talk_marked=False
    self.talk_client_id=None
    pack_ui.reset(self)
    self.jedi_convo_seq=0
    self.talk_seen=0
    self.hinted=False
    self.level_done=None
    self.level_decided=None
    self.gear_considered=None
    self.gear_tick_seen=None
    self.own_seen=None
    self.body_seen=None
    self.scout_state=scout.new_state()
    self._sync_host_journey_mark(departed_name=old_name)
    self.make_in_game=True
    self.last_making=time.monotonic()
    summary=retire.parted_summary(old_name,returned_items)
    self._set(
        connected=False,
        gear=None,
        level_options=None,
        context=dict(connected=False),
        memory='Nothing remembered yet.',
        error='',
        last_action=summary,
    )
    self._tell(f'You and {old_name} parted ways.')
