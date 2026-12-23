"""Companion personality. Methods share the active Controller instance."""
import time
from . import force_bond
from . import discipline as disciplines
from .life import fallback_chapter, next_step, record_text, roll_hidden, unwritten
from .persona import hurried, pressing
from .profile import GOAL_SLOTS
from .profile import ASK_COSTLY, ASK_OWED, SMALL_THINGS, OWNED_UP_STEP, REGARD_STEP, TRUST_STEP, debt
from .companion_rules import (
    CHANGED_STEP, LIFE_PACE_SECONDS, LIFE_THINK_QUIET, LIFE_TRIES, PLAY_SAVE_SECONDS, PLAY_TICK_MOST,
    TROUBLED_STEP, TROUBLES_TO_MOVE, _is_non_factual_claim,
)


# Their stand between light and dark: stated by them, moved only by what they live through

def _maybe_stand(self,now):
    """A character written before stands were kept is asked once where they stand."""
    profile=self.profile.snapshot()
    if (profile.get('alignment') is not None or not profile.get('sheet') or self.state['mode']!='player2'
            or not profile['game_client_id'] or self.pending or self.unanswered or now-self.last_stand_try<120):
        return
    self.last_stand_try=now
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'state_alignment'):
        return
    self.pending=(self.executor.submit(client.state_alignment,profile),self.epoch,('stand',))
    self.last_think=now
    self._set(busy=True,error='')


def _maybe_nature(self,now):
    """Each character is asked once, as themselves, what their temperament is."""
    profile=self.profile.snapshot()
    if (isinstance(profile.get('nature'),dict) or not profile.get('sheet') or self.state['mode']!='player2'
            or not profile['game_client_id'] or self.pending or self.unanswered or now-self.last_nature_try<120):
        return
    self.last_nature_try=now
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'state_nature'):
        return
    self.pending=(self.executor.submit(client.state_nature,profile),self.epoch,('nature',))
    self.last_think=now
    self._set(busy=True,error='')


def _maybe_appraise(self,context,now):
    """The game's own measure of the player has just moved: they did something it counts as light or dark.
        The companion, having seen it, forms its own view. Talk alone never comes here: only a deed the
        game itself has judged."""
    stands=(context.get('partner_alignment') or {}).get('value')
    if type(stands) is not int:
        return
    if self.partner_stood is None or not context.get('connected'):
        self.partner_stood=stands  # where they stood when the companion first saw them, or while it was away
        return
    if stands==self.partner_stood or self.pending or self.unanswered:
        return
    shift,self.partner_stood=stands-self.partner_stood,stands
    if time.monotonic()<self.own_shift_until:
        self.own_shift_until=float('-inf')
        return  # it moved because of what they said to the companion, who has already answered that
    self._goal_event('deed',context,now,toward='light' if shift>0 else 'dark')   # by the game's own count
    profile=self.profile.snapshot()
    partner=self._partner_name()
    happened=[]
    try:
        happened=[e['text'] for e in reversed(self._memory().select(kinds=('conversation','fight','fell'),limit=8))]
        self._memory().append('noted','What '+partner+' had just done counted toward the '+('dark' if shift<0 else 'light')+
                              ' side.',how='saw',module=context.get('module') or '',people=[partner])
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    if self.state['mode']!='player2' or not profile['game_client_id'] or not profile.get('sheet') or not profile.get('alignment'):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'appraise'):
        return
    self.pending=(self.executor.submit(self._evidenced,client.appraise,profile,happened,happened,partner,shift),self.epoch,
                  ('appraise',dict(shift=shift,partner=partner,happened=happened[-2:],module=context.get('module') or '',
                                   asked=happened)))
    self.last_think=now
    self._set(busy=True,error='',last_action='They are taking in what '+partner+' just did.')


def _write_life(self,now):
    """Their autobiography, a piece at a time in the background: first the bones, then a chapter per call.
        A reply always goes first: nothing is begun while they are answering or the player is waiting."""
    if self.life_pending and self.life_pending[0].done():
        future,step,name=self.life_pending
        self.life_pending=None
        profile=self.profile.snapshot()
        # Still wanted: the bones while there are none, a chapter while it is unwritten (whatever is next now).
        wanted=next_step(profile)=='skeleton' if step=='skeleton' else step in unwritten(profile)
        if profile.get('sheet') and profile['name']==name and wanted:
            try:
                written=future.result()
                if step=='skeleton':
                    self.profile.begin_life(written,roll_hidden(sensitive=self.life_roll),explicit=self.life_roll is not None)
                else:
                    self._keep_chapter(step,written)
            except Exception as error:
                self.life_tries[step]=self.life_tries.get(step,0)+1
                if step!='skeleton' and self.life_tries[step]>=LIFE_TRIES:
                    self._keep_chapter(step,fallback_chapter(profile,profile['life'],step))
                self._set(memory='A piece of their life was not written ('+str(error)[:100]+').')
    profile=self.profile.snapshot()
    step=next_step(profile,self.life_first)
    if (self.life_pending or not step or self.state['mode']!='player2' or not profile['game_client_id'] or self.pending
            or self.unanswered or self.talk or (self.state.get('context') or {}).get('fighting')
            or now-self.last_life<LIFE_PACE_SECONDS or now-self.last_think<LIFE_THINK_QUIET
            or (step=='skeleton' and self.life_tries.get(step,0)>=LIFE_TRIES)):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'write_life_bones'):
        return
    self.last_life=now
    call=(client.write_life_bones,profile) if step=='skeleton' else (client.write_life_chapter,profile,step)
    self.life_pending=(self.life_executor.submit(*call),step,profile['name'])


def _life_after(self,message,reply,read):
    """After a reply to the player's own line, two small questions are asked in the background (life.py). Was
        the player asking about a part of their life that is not written yet? Then it is written next. Did the
        reply tell something from a chapter that had come back to them? Then what they said goes into the
        panel's journal. Neither is asked when there is nothing it could be about."""
    recalled,self.life_recalled=self.life_recalled,None
    if message.startswith('['):
        return
    profile=self.profile.snapshot()
    if not profile['game_client_id']:
        return
    client=self.client_factory(profile['game_client_id'])
    left=unwritten(profile)
    if read=='ask' and left and hasattr(client,'life_asked'):
        self.life_sides.append((self.life_executor.submit(client.life_asked,profile['name'],message,left),'asked',profile['name']))
    chapters=(profile.get('life') or {}).get('chapters') or {} if isinstance(profile.get('life'),dict) else {}
    back=[key for key in (recalled[1] if recalled and recalled[0]==message else []) if key in chapters]
    # A chapter that holds another version can be told, either way, without having come back to them: what it
    # says is on their sheet. So when the player was trying to get something out of them it is always asked about.
    guarded=[key for key in chapters if chapters[key].get('public') and key not in back] if read in ('ask','persuade','pressure') else []
    came={key:chapters[key] for key in back+guarded}
    if came and hasattr(client,'life_told'):
        self.life_sides.append((self.life_executor.submit(client.life_told,profile['name'],reply,came),'told',(profile['name'],reply)))


def _life_sides_done(self):
    """What those small questions came back with. One that failed moves nothing and writes nothing."""
    waiting=[]
    for future,kind,about in self.life_sides:
        if not future.done():
            waiting.append((future,kind,about))
            continue
        try:
            answer=future.result()
        except Exception:
            continue
        profile=self.profile.snapshot()
        if kind=='asked':
            if answer and profile['name']==about and answer in unwritten(profile):
                self.life_first=answer
        elif profile['name']==about[0] and isinstance(answer,dict):
            for key in answer.get('told') or []:
                self.profile.note_told(key,about[1],cover=key in (answer.get('other') or []),
                                       truth=key in (answer.get('true') or []))
    self.life_sides=waiting


def _keep_chapter(self,key,chapter):
    """A chapter of their life is kept in their profile and in their record, where the search by meaning
        finds it when what is said bears on it."""
    self.profile.set_life_chapter(key,chapter)
    try:
        self._memory().append('life',record_text(key,chapter),how='lived',people=chapter.get('people') or [],
                              source=dict(chapter=key,tell=chapter.get('tell','freely')))
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _play_clock(self,now,save=False):
    """Counts time with them in the game into their profile."""
    if self.last_play_tick is not None and self.bridge.host and self.bridge.guest and self.state.get('connected'):
        self.played_unsaved+=min(max(now-self.last_play_tick,0),PLAY_TICK_MOST)
    self.last_play_tick=now
    if self.played_unsaved>=PLAY_SAVE_SECONDS or (save and self.played_unsaved>0):
        added=self.played_unsaved
        self.profile.add_played(added)
        self.played_unsaved=0.0
        self.profile.trust_by_time()  # time together with no cause for doubt earns trust, slowly
        force_bond.tick_bond_progress(self,added,self.state.get('context') or {})


def _refused(self,message,reply):
    """Asked something that would cost them, or threatened, and nothing was done in the game. Whether that was
        a refusal is read from what they answered, off to the side, and only when something hangs on it (a score
        they hold, a want to hold their own): many things asked of them have nothing in the game to be done, and
        agreeing to one of those is no refusal. A mind that cannot be asked: their doing nothing is taken for it."""
    profile=self.profile.snapshot()
    hangs=self.profile.open_score() or any((profile.get(slot) or {}).get('kind')=='ground' and not profile[slot]['done']
                                           for slot in GOAL_SLOTS)
    if not hangs:
        return
    said=' '.join(message.split())[:100]
    client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] and self.state['mode']=='player2' else None
    if reply and hasattr(client,'refused'):
        self.refusals.append((self.life_executor.submit(client.refused,profile['name'],message,reply),said))
    else:
        self._refusal(said)


def _refusal(self,said):
    self._goal_event('refused',self.state['context'],time.monotonic())
    if self.profile.settle_score():
        self._noted('refused their partner ("'+said+'"), and with that a score they had held was settled.')


def _refusals_done(self):
    """What those readings came back with. One that was not read counts for nothing."""
    waiting=[]
    for future,said in self.refusals:
        if not future.done():
            waiting.append((future,said))
            continue
        try:
            if future.result() is True:
                self._refusal(said)
        except Exception:
            pass
    self.refusals=waiting


def _note_yes(self,message,intent,reply=''):
    """What their answer to something asked of them does to what is owed and held between them. Returns True
        when they were made to do it (a threat that worked): they then do the least that satisfies it.

        Asked and they set about it: a yes. It is counted (a yes makes the next one easier for a while); when it
        cost them something their partner owes them for it; and when their partner had called in a debt, the debt
        is paid. Pressed and they set about it: made to. A score is held for it. Asked something that would cost
        them and they do nothing: a refusal, which settles the oldest score they hold."""
    asked,self.ask_read=self.ask_read,None
    if message.startswith('['):
        return False
    called,self.favour_due=self.favour_due>0,max(0,self.favour_due-1)
    if not asked or asked[0]!=message:
        return False
    if asked[2] not in ASK_OWED:
        # Read as an order or a threat, yet as asking nothing: the two cannot both be so (seen on the free
        # model: "Then open that footlocker for me" was read so, and the debt it paid stayed unpaid). An order
        # asks at least a trifle.
        if asked[1] not in ('direct','pressure'):
            return False
        asked=(asked[0],asked[1],'trifle')
    said=' '.join(message.split())[:100]
    acted=intent['kind'] not in ('keep','wait')
    try:
        if asked[1]=='pressure' and acted:
            self.profile.hold_score('They made you do it under threat: "'+said+'"')
            self._noted('was made to do something under threat: "'+said+'"')
            self._goal_event('made',self.state['context'],time.monotonic())
            return True
        if asked[1]=='pressure':
            self._refused(message,reply)   # a threat, and nothing done: whether they refused it is read from their answer
        if asked[1]!='direct':
            return False
        if acted:
            yeses=self.profile.said_yes()
            owed=debt(self.profile.snapshot().get('bond'))['balance']
            if called and owed>0:
                self.favour_due=0
                self.profile.owe('by_partner',min(3,owed),'They called in what you owed them, and you paid it: "'+said+'"')
                self._noted('paid what they owed their partner by doing what was asked: "'+said+'"')
            else:
                if ASK_OWED[asked[2]]:
                    self.profile.owe('by_partner',ASK_OWED[asked[2]],'You did what they asked of you: "'+said+'"')
                elif yeses%SMALL_THINGS==0:
                    # Nearly everything asked of them in this game is small ("open that", "come here"). One
                    # small thing after another adds up to something owed.
                    self.profile.owe('by_partner',1,'You have done one small thing after another for them.')
                    self._goal_event('errands',self.state['context'],time.monotonic())
                if asked[2] in ASK_COSTLY and hurried(pressing(self.state['context'])):
                    # No time to weigh it: people remember afterwards who hurried them.
                    self.profile.owe('by_partner',1,'You gave way with no time to think it over: "'+said+'"')
        elif asked[2] in ASK_COSTLY:
            self._refused(message,reply)   # asked something that would cost them, and nothing done
    except ValueError as error:
        self._set(error=str(error))
    return False


def _noted(self,what):
    """Something between the two goes into their record, in plain words, so that they know of it later."""
    try:
        self._memory().append('noted',self.profile.snapshot()['name']+' '+what,how='saw',
                              module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _move_bond(self,inner,line,claimed=False,read=None):
    """What one of the player's lines did to their trust and regard. The model gave the words (how it landed,
        trust more or less); the sizes are fixed in profile.py, and each move is kept with the line that caused it.
        claimed: the reader took the line as stating a fact about the player or about what happened."""
    about='"'+' '.join(line.split())[:120]+'"'
    try:
        step=REGARD_STEP.get(inner.get('landed'),0)
        if step:
            self.profile.move_bond('regard',step,'They said '+about+' and it left you '+inner['landed']+'.',talk=True)
        # Owning up counts once for each lie they had caught, and not at all for one they had not. It comes first:
        # measured live, one person marked the player's own admission "not believed" (it was the old story they
        # had not believed), and the admission was charged as a third lie.
        owned=self.profile.own_up() if inner.get('owns_up') else None
        if inner.get('believed')=='no' and not owned and read!='offer':
            # They did not believe it. That costs trust once, by its own step, and is kept in their record with
            # what it went against, so that it can be brought up again.
            against=inner.get('doubt') or ''
            cost=self.profile.lie_caught(line)   # more each time: the first lie is a slip, a habit is a character
            self.profile.move_bond('trust',-cost,'They told you '+about+' and you did not believe it'+
                                   (': '+against.rstrip('. ') if against else '')+'.')
            name=self.profile.snapshot()['name']
            partner=((self.state['context'].get('leader') or {}).get('name')) or 'their partner'
            try:
                self._memory().append('noted',name+' did not believe '+partner+', who said: '+about+
                                      ('. It went against: '+against.rstrip('. ')+'.' if against else '.'),
                                      how='concluded',module=self.state['context'].get('module') or '',
                                      people=[partner] if partner!='their partner' else [])
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            return
        if claimed and inner.get('believed') in ('yes','unsure') and not owned and not _is_non_factual_claim(line,read):
            ctx_now=self.state.get('context') or {}
            self.profile.take_on_trust(line,module=str(ctx_now.get('module') or ''),place=str(ctx_now.get('area') or ''))  # they could not check it: it may yet be found out (_maybe_find_out)
        # The lie was paid for when it was caught: admitting it is not charged for again.
        step=TRUST_STEP.get(inner.get('trust'),0)
        if step and not (owned and step<0):
            self.profile.move_bond('trust',step,'They said '+about+' and you trusted them '+('more' if step>0 else 'less')+' for it.')
        if owned:
            self.profile.move_bond('trust',OWNED_UP_STEP,'They owned up to one of the lies you had caught them in.' if owned['others']
                                   else 'They owned up to having lied when they said "'+owned['line']+'".')
    except ValueError as error:
        self._set(error=str(error))


def _bond_from_view(self,seen,view):
    """What a deed they witnessed did to their trust and regard: by how much it mattered to them (0 to 3),
        and trust only when it mattered most."""
    matters=view.get('matters') if type(view.get('matters')) is int else 0
    way=dict(approve=1,disapprove=-1).get(view.get('feeling'),0)
    if not way or matters<=0:
        return
    told=': '+seen['happened'][-1].rstrip('. ') if seen.get('happened') else ''
    cause=('You came through a fight with '+seen['partner']+told+'.' if seen.get('kind')=='fight' else
           'You saw what '+seen['partner']+' did'+told+'.')
    try:
        self.profile.move_bond('regard',way*min(3,matters),cause)
        if matters>=3:
            self.profile.move_bond('trust',1 if way>0 else -2,cause)
    except ValueError as error:
        self._set(error=str(error))


def _maybe_appraise_again(self,context,now):
    """A view of a fight or a deed the minute had no room for: asked again, with what they saw then, once they are
        free, until APPRAISE_KEEP_SECONDS from when it was first turned away."""
    again=self.appraise_again
    if not again or now<again['at']:
        return
    if now>again['until'] or again['epoch']!=self.epoch or self.state['mode']!='player2':
        self.appraise_again=None
        return
    if not context.get('connected') or self.pending or self.unanswered or self.talk:
        return
    profile=self.profile.snapshot()
    seen=again['seen']
    fight=seen.get('kind')=='fight'
    client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] and profile.get('sheet') else None
    if client is None or not hasattr(client,'after_fight' if fight else 'appraise'):
        self.appraise_again=None
        return
    self.appraise_again=None
    call=(self.executor.submit(self._evidenced,client.after_fight,profile,seen['asked'],seen['asked'],seen['partner']) if fight else
          self.executor.submit(self._evidenced,client.appraise,profile,seen['asked'],seen['asked'],seen['partner'],seen['shift']))
    self.pending=(call,self.epoch,('appraise',seen,again['until']))
    self.last_think=now
    self._set(busy=True,error='',last_action='They take in what they had no room to before.')


def _take_appraisal(self,seen,view):
    """Their view goes into their record. Whether it moves their own stand is decided here, by rule:
        the model says how deep it went; the number is kept by code and never moves without a recorded cause."""
    name=self.profile.snapshot()['name']
    fight=seen.get('kind')=='fight'
    way='dark' if seen['shift']<0 else 'light'
    cause=(('A fight ended'+(': '+seen['happened'][-1].rstrip('. ') if seen['happened'] else '') if fight else
            seen['partner']+' did something that counted toward the '+way+' side'+
            ('. Last heard: '+seen['happened'][-1] if seen['happened'] else ''))+'. '+name+' thought: "'+view['thought']+'"')
    try:
        played=self._memory().last_played
        self._memory().append('opinion',name+' thought, '+('after the fight' if fight else 'of what '+seen['partner']+' did')+
                              ': "'+view['thought']+'"',
                              how='concluded',module=seen['module'],people=[seen['partner']],
                              source=dict(feeling=view['feeling'],matters=view['matters'],shift=seen['shift'],
                                          touches=view.get('touches','')))
    except Exception as error:
        played=None
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self._bond_from_view(seen,view)
    action='They '+dict(approve='approved of',disapprove='disapproved of',mixed='had mixed feelings about',
                        indifferent='were indifferent to')[view['feeling']]+(
                            ' how the fight went.' if fight else ' what '+seen['partner']+' did.')
    moved=None
    if view['toward'] in ('lighter','darker'):
        if view['shaken']=='changed':
            moved=self.profile.shift_alignment(view['toward'],CHANGED_STEP,cause,played)
        elif view['shaken']=='troubled' and self.profile.press_alignment(view['toward'],cause)>=TROUBLES_TO_MOVE:
            moved=self.profile.shift_alignment(view['toward'],TROUBLED_STEP,
                                               'The last of several things that troubled them. '+cause,played)
    if moved and moved[0] is not None and moved[0]!=moved[1]:
        action+=' It moved where they stand: '+str(moved[0])+' to '+str(moved[1])+'.'
        try:
            self._memory().append('noted',name+"'s own stand moved toward the "+('light' if view['toward']=='lighter' else 'dark')+
                                  ' ('+str(moved[0])+' to '+str(moved[1])+'). '+cause,how='concluded',module=seen['module'])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
    speaks=bool(view['say']) and self._may_speak_unasked(view)
    if view['say'] and not speaks:
        action+=' They kept what they made of it to themselves.'  # they have spoken unasked within the hour
    self._set(error='',last_action=action)
    if speaks:
        self.last_spoken=self.last_unprompted=time.monotonic()
        for pending_open in self.goal_to_say:
            if isinstance(pending_open,dict) and isinstance(pending_open.get('after'),(int,float)):
                pending_open['after']=max(pending_open['after'],self.last_spoken+180.0)
        # What they choose to say about it is part of the conversation, so a later reply knows it was said.
        self.profile.record_turn('[A fight has just ended.]' if fight else '[You watched what '+seen['partner']+' just did.]',
                                 view['say'],[])
        if self.bridge.guest:
            self._say(view['say'])


@staticmethod
def _bond_now(profile):
    """How things stand between the two, as the player is told of changes in it."""
    bond=profile.get('bond') or {}
    return dict(trust=bond.get('trust'),regard=bond.get('regard'),balance=debt(bond)['balance'],
                scores=sum(1 for s in bond.get('scores') or [] if isinstance(s,dict) and not s.get('settled')))


def _own_alignment(self):
    """The game's own measure of them, read at most every few seconds."""
    read=getattr(self.bridge,'own_alignment',None)
    now=time.monotonic()
    if read is not None and (self.alignment_seen is None or now-self.alignment_seen[0]>5):
        try:
            value=read()
        except Exception:
            value=None
        # While their body is out of the world the game cannot say; the last thing it said stands. Seen in a
        # hidden game, 2026-11-15: with nothing read, the hold on the other side's powers fell away.
        last=(self.alignment_seen or (0,None))[1]
        self.alignment_seen=(now,value if value is not None else last)
    return (self.alignment_seen or (0,None))[1]


def _maybe_discipline(self,context,now):
    """What they fight with is theirs to state, once, from their own life, or to explain when the player picked
        it at creation (discipline.py). A small call of its own."""
    if self.discipline_future is not None:
        if not self.discipline_future.done():
            return
        future,self.discipline_future=self.discipline_future,None
        try:
            kept=future.result()
        except Exception as error:
            self._set(last_action='What they fight with was not stated: '+str(error)[:120])
            return
        profile=self.profile.snapshot()
        if profile.get('arms_chosen'):
            kept=dict(kept,arms=profile['arms_chosen'],chosen_by='player')
        kept=self.profile.set_discipline(disciplines.clean(kept))
        line=disciplines.line(profile['name'],kept)
        try:
            self._memory().append('noted',line,how='said',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(last_action=line)
        self.gear_considered=None      # what they hold is looked at again in the light of it
        return
    profile=self.profile.snapshot()
    if (profile.get('discipline') or self.state['mode']!='player2' or not profile.get('game_client_id') or not profile.get('sheet')
            or now-self.discipline_tried<60):
        return
    self.discipline_tried=now
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'choose_discipline'):
        return
    self.discipline_future=self.life_executor.submit(client.choose_discipline,profile,context.get('own_sheet'),profile.get('arms_chosen'))
