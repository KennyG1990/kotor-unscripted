"""Companion tasks. Methods share the active Controller instance."""
import math
import time
from .build import SKILL_NAMES, wearable
from . import bench
from . import prep
from . import stealth
from . import trade
from . import loot
from .persona import why_not
from .playtest_guard import unchecked_unlocked_containers
from . import promise as promises
from .player2 import SAFE_KINDS
from . import talk as talking
from .companion_rules import (
    AWAY_REFUSALS, HAND_BACK_SECONDS, HELD_ACTIONS, HELD_SECONDS, PLAN_REACH, PLAN_REACH_SOMEONE,
    PLAN_STEP_SECONDS, TASK_MARK, TASK_ROUNDS,
)


# Doing: what came of something they tried

def _watch_attempt(self,context,now):
    """They tried a lock, a terminal or some other thing in the world. What the game then says and shows
        (refused and why; unlocked; opened; nothing changed) goes into their record and is told to them as a
        stage direction, so that what they say about it is what happened and not what they hoped."""
    attempt=getattr(self.bridge,'last_attempt',None)
    told=getattr(self,'attempt_line',None)
    if attempt and self.step is None and self._in_fight(context):
        self.bridge.last_attempt=None
        if not self.task and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
            self.intent=dict(kind='follow',target_id=None,skill=None)
        line='started toward '+attempt['name']+', then broke off because a fight began.'
        self._set(last_action='They '+line)
        told=self.attempt_line='You '+line
        attempt=None
    if attempt and self._here(context):
        target=next((x for x in context.get('nearby',[]) if x.get('id')==attempt['id']),None)
        guest_ch=getattr(self.bridge,'guest',None)
        own_pos=(context.get('own') or {}).get('pos')
        if (hasattr(guest_ch,'cmd') and attempt.get('type')!='door' and not attempt.get('refused')
                and isinstance(own_pos,(list,tuple)) and target and (target.get('dist') or 99)>loot.REACH):
            if attempt.get('reissue_at') and now>=attempt['reissue_at']:
                attempt.pop('reissue_at',None)
                cmd_verb='coopskill '+str(attempt['skill']) if attempt['kind']=='use_skill' else 'coopuse'
                try:
                    guest_ch.cmd(f"{cmd_verb} {attempt['id']}")
                except Exception:
                    pass
            elif now-attempt['since']>=2.2:
                prev_p=attempt.get('check_pos')
                if prev_p is None:
                    attempt['check_pos'],attempt['check_at']=list(own_pos),now
                elif math.hypot(own_pos[0]-prev_p[0],own_pos[1]-prev_p[1])>0.4:
                    dt=min(2.5,max(0.0,now-attempt.get('check_at',now)))
                    bonus=float(attempt.get('walk_bonus') or 0.0)
                    if bonus<20.0:
                        add=min(dt,20.0-bonus)
                        attempt['since']+=add
                        attempt['walk_bonus']=bonus+add
                        if self.step and 'since' in self.step:
                            self.step['since']+=add
                    attempt['check_pos'],attempt['check_at']=list(own_pos),now
                elif now-attempt.get('check_at',now)>=2.2:
                    way_door=next((d for d in context.get('nearby',[])
                                   if d.get('type')=='door' and d.get('open') is False and (d.get('dist') or 99)<=3.2),None)
                    if way_door and not way_door.get('locked') and attempt.get('opened_way_door')!=way_door.get('id'):
                        attempt['opened_way_door']=way_door.get('id')
                        attempt['reissue_at']=now+1.4
                        attempt['since']+=5.0
                        attempt['check_at']=now+2.0
                        try:
                            guest_ch.cmd('coopdoor '+str(way_door['id']))
                        except Exception:
                            pass
                        return
                    if way_door and way_door.get('locked'):
                        attempt['refused']='a locked door stood in the way'
        late=now-attempt['since']>12+(attempt.get('far') or 0)
        unlocked=bool(attempt.get('locked') and target and target.get('locked') is False)
        opened=bool(not attempt.get('open') and target and target.get('open'))
        disarmed=bool(attempt.get('trap') and attempt.get('skill')=='demolitions'
                      and not attempt.get('refused')
                      and ((target is None and now-attempt['since']>=1.0)
                           or (target is not None and not target.get('trap'))))
        holds=bool(attempt.get('container')) and not attempt.get('refused')
        taken=self._take_for_partner(attempt,target) if holds else None
        holds=holds and bool(attempt.get('container'))  # an engine that cannot say has just said so
        if attempt.get('refused'):
            outcome='It could not be done: '+why_not(attempt['refused'])+'.'
        elif taken is not None:
            # What the game holds in it, by the game: it went to their partner, and it is what they are told.
            partner=(context.get('leader') or {}).get('name') or 'their partner'
            outcome=('It worked: it is unlocked now. ' if unlocked else '')+loot.outcome(taken,partner)
            if loot.found(taken):
                self._tell(loot.notice(self.profile.snapshot()['name'],taken,attempt['name']))
        elif (unlocked or opened) and holds and not late:
            return  # a container: what is in it is still to be had
        elif disarmed:
            outcome='It worked: the trap is disarmed.'
        elif unlocked:
            outcome='It worked: it is unlocked now.'
        elif opened:
            outcome='It is open now.'
        elif late:
            outcome=('It did not work: it is still locked.' if target and target.get('locked') else
                     'Nothing came of it that can be seen.')
        else:
            return  # still to be seen
        if taken is None and (holds or attempt.get('unseen')) and not outcome.startswith(('It did not','It could not')):
            outcome+=' '+loot.UNSEEN
        self.bridge.last_attempt=None
        if attempt['kind']=='use_skill' and outcome.startswith(('It worked','It is open now.')):
            self._goal_event('skill',context,now,skill=attempt.get('skill'))   # a skill of theirs worked, by the game
        how=(SKILL_NAMES.get(attempt.get('skill') or '','their skill')+' on ' if attempt['kind']=='use_skill' else 'to use ')
        line='tried '+how+attempt['name']+'. '+outcome
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' '+line,how='saw',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(last_action='They '+line)
        step=self.step
        if (step and step.get('outcome') is None and step['intent'].get('target_id')==attempt['id']
                and step['intent']['kind'] in ('interact','use_skill')):
            # A step of a list: what came of it is told with the rest, when the list ends. A door they went
            # to open and that stayed shut did not work, whatever else can or cannot be seen.
            worked=not (attempt.get('refused') or outcome.startswith('It did not work')
                        or (attempt['kind']=='interact' and attempt.get('type')=='door' and outcome.startswith('Nothing came')))
            step['outcome']=(worked,line.rstrip('.'))
        else:
            told=self.attempt_line='You '+line
            if (not self.plan and self.step is None and not self.task
                    and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait')):
                self.intent=dict(kind='follow',target_id=None,skill=None)
    if told and self.state['mode']=='player2' and not self.pending and not self.unanswered:
        self.attempt_line=None
        self.attempt_of_list=False
        asks,self.attempt_suffix=self.attempt_suffix,None
        self._chat('[What happened, as it really was, not a new command from your partner] '+told+
                   (asks or ' Tell your partner what happened in a few words, as it was. Do not try again unless they ask.'))
    elif told and self.state['mode']!='player2':
        self._untold()


def _take_for_partner(self,attempt,target):
    """They are at a container they went to open. What the game gave their partner from it, or None while that
        cannot be had (they are still on their way, it has not opened, the player has a container screen up). An
        engine that cannot say at all leaves the attempt as it always was, marked as one whose contents nobody saw."""
    take=getattr(self.bridge,'take_for_player',None)
    if take is None or not target or (target.get('dist') if target.get('dist') is not None else 99)>loot.REACH:
        return None
    try:
        taken=take(attempt['id'])
    except ValueError:
        return None
    if taken is None:
        attempt['container'],attempt['unseen']=False,True
    return taken


# Several actions in one reply

@staticmethod
def _here(context):
    """Whether they are there to act and to be judged. During a scene or a conversation the game takes their
        body out of the world for a moment and nothing is listed around them (seen in a hidden game: an attempt
        was then told as "nothing came of it" and a step as "lost sight of it")."""
    return bool(context.get('connected') and context.get('actions_allowed',True))


def _in_fight(self,context):
    """A fight is going on around them. The game itself sends their character into it (an idle co-op character
        joins a fight it stands in: seen in a hidden game, 2026-11-13, joined in four seconds with nothing sent),
        so nothing else is asked of their body until it is over."""
    return bool(context.get('fighting'))


def _hold(self,context,now):
    """While they are not there, nothing they began is judged and the wait is not counted against it."""
    if self._here(context):
        self.held_at=None
        return
    if self.held_at is not None:
        for clock in (self.step,getattr(self.bridge,'last_attempt',None)):
            if clock and 'since' in clock:
                clock['since']+=now-self.held_at
    self.held_at=now


def _step_words(self,intent,context=None):
    """A step in plain words, for what they are told of it and what the panel shows."""
    context=context if context is not None else self.state['context']
    nearby=context.get('nearby') or []
    target=next((x for x in nearby if x.get('id')==intent.get('target_id')),None) or {}
    name=target.get('name') or target.get('tag')
    if not name:   # someone travelling with them, out of sight for the moment
        leader=context.get('leader') or {}
        name=(leader.get('name') if leader.get('id') is not None and leader.get('id')==intent.get('target_id') else
              next((n for n,i in (context.get('travellers') or {}).items() if i==intent.get('target_id')),None))
    name=name or 'it'
    kind=intent['kind']
    if kind=='gift':
        return 'hand '+self._carried_name(intent.get('skill'))+' to '+(name if name!='it' else 'them')
    if kind=='duel':
        return 'square up to '+(name if name!='it' else 'them')
    if kind=='pazaak':
        return 'sit down to pazaak with '+(name if name!='it' else 'them')
    if kind=='follow':
        return 'take up following again'
    if kind=='wait':
        return 'stay put'
    if kind=='approach':
        return 'go over to '+name
    if kind=='use_skill':
        return 'try '+SKILL_NAMES.get(intent.get('skill') or '','a skill')+' on '+name
    if kind=='use_item':
        return 'use '+self._carried_name(intent.get('skill'))+(' on '+name if intent.get('target_id') and name!='it' else '')
    if kind=='use_power':
        return 'use '+str(intent.get('skill') or 'the Force')+(' on '+name if intent.get('target_id') and name!='it' else '')
    if kind=='stealth':
        return 'cloak in stealth' if stealth.normalize_mode(intent.get('skill'))!='off' else 'come out of stealth'
    if kind=='upgrade':
        return 'upgrade gear at '+(name if name!='it' else 'the workbench')
    if kind=='shop':
        return 'trade with '+(name if name!='it' else 'the merchant')
    if kind=='hand_back':
        return 'hand '+self._carried_name(intent.get('skill'))+' back'
    return 'use '+name


def _plan_thing(self,intent,context):
    """The thing a step is about: as they see it around them, or, once it has slipped out of that (someone
        walking at the edge of it), as the game still lists it. None when it is gone."""
    seen=next((x for x in context.get('nearby') or [] if x.get('id')==intent.get('target_id')),None)
    where=getattr(self.bridge,'where',None)
    return seen or (where(intent.get('target_id')) if where and intent.get('target_id') else None)


def _plan_step(self,intent,context,now):
    target=self._plan_thing(intent,context) or {}
    own=(context.get('own') or {}).get('pos')
    far=target.get('dist')
    if far is None and own and target.get('pos'):
        far=math.dist(own[:2],target['pos'][:2])
    return dict(intent=dict(intent),since=now,words=self._step_words(intent,context),outcome=None,finished=None,
                name=target.get('name') or target.get('tag') or 'it',far=far or 0)


def _plan_begin(self,intent,then,now):
    """A reply carried more than one action. The first has just been sent to the game; the rest wait their turn."""
    context=self.state['context']
    self.plan=[dict(step) for step in then]
    self.plan_done=[]
    self.step=self._plan_step(intent,context,now)
    return ' Then: '+'; then '.join(self._step_words(step,context) for step in self.plan)+'.' if self.plan else ''


def _plan_drop(self):
    self.plan,self.plan_done,self.step=[],[],None


def _untold(self):
    """What was waiting to be told them of a list that is now beside the point is not told. (Seen in a hidden
        game: told to stop, they were then asked for the next steps of the job they had just given up, and went
        on with it.)"""
    self.attempt_line,self.attempt_suffix,self.attempt_of_list=None,None,False


def _step_state(self,step,context,now):
    """Where the step being carried out stands, by what the game shows: ('running', ''), or ('done' or
        'failed', what came of it in words)."""
    intent=step['intent']
    kind,name=intent['kind'],step['name']
    if kind=='follow':
        return 'done','took up following again'
    if kind=='wait':
        return 'done','stayed put'
    if kind=='hand_back':
        return 'done','handed '+self._carried_name(intent.get('skill'))+' back'
    if kind=='stealth':
        want_on=stealth.normalize_mode(intent.get('skill'))!='off'
        if now-step['since']<stealth.STEP_SECONDS:
            return 'running',''
        own=context.get('own_sheet')
        if isinstance(own,dict) and 'stealthed' in own and bool(own.get('stealthed'))!=want_on:
            try:
                fresh=self.bridge.sheet()
                if isinstance(fresh,dict):
                    self.bridge.own_sheet=context['own_sheet']=own=fresh
            except Exception:
                pass
        if isinstance(own,dict) and 'stealthed' in own and bool(own.get('stealthed'))!=want_on:
            if now-step['since']<stealth.SETTLE_TIMEOUT:
                return 'running',''
            return 'failed','could not enter stealth' if want_on else 'could not leave stealth'
        return 'done',('cloaked in stealth' if want_on else 'came out of stealth')
    if kind=='upgrade':
        if step.get('outcome') is not None:
            worked,line=step['outcome']
            return ('done' if worked else 'failed'),line
        if now-step['since']>bench.STEP_TIMEOUT+step['far']:
            return 'failed','could not finish at the workbench in time'
        return 'running',''
    if kind=='shop':
        if step.get('outcome') is not None:
            worked,line=step['outcome']
            return ('done' if worked else 'failed'),line
        if now-step['since']>trade.STEP_TIMEOUT+step['far']:
            return 'failed','could not finish trading in time'
        return 'running',''
    if kind in ('use_item','use_power'):
        if now-step['since']<prep.STEP_SECONDS:
            return 'running',''
        used=self._carried_name(intent.get('skill')) if kind=='use_item' else str(intent.get('skill') or 'the Force')
        on=''
        if intent.get('target_id'):
            leader=context.get('leader') or {}
            who=(leader.get('name') if leader.get('id')==intent.get('target_id') else
                 next((n for n,i in (context.get('travellers') or {}).items() if i==intent.get('target_id')),None))
            on=' on '+(who or name) if (who or name)!='it' else ''
        return 'done','used '+used+on
    target=self._plan_thing(intent,context)
    own=(context.get('own') or {}).get('pos')
    reach=PLAN_REACH_SOMEONE if (target or {}).get('type','creature')=='creature' else PLAN_REACH
    near=bool(target and own and target.get('pos') and math.dist(own[:2],target['pos'][:2])<=reach)
    late=now-step['since']>PLAN_STEP_SECONDS+step['far']
    if kind=='approach':
        if near:
            return 'done','went over to '+name
        if target is None:
            return 'failed','lost sight of '+name+' on the way'
        return ('failed','did not reach '+name) if late else ('running','')
    if step.get('outcome'):  # the game's own answer to an attempt, as _watch_attempt read it
        worked,line=step['outcome']
        return ('done' if worked else 'failed'),line
    attempt=getattr(self.bridge,'last_attempt',None)
    mine=attempt if attempt and attempt.get('id')==intent['target_id'] else None
    if (kind=='interact' and near and (target or {}).get('type')!='door' and now-step['since']>=3
            and not (attempt and attempt.get('refused')) and not (mine and mine.get('container'))):
        # They reached the thing and used it. (A container is waited for: what the game holds in it is what
        # came of using it, and _watch_attempt reads that.)
        if mine:
            self.bridge.last_attempt=None
        return 'done','used '+name+(', and did not see what, if anything, was in it' if mine and mine.get('unseen') else '')
    if now-step['since']>PLAN_STEP_SECONDS+step['far']+6:
        return 'failed','could not '+step['words']+': nothing came of it'
    return 'running',''


def _plan_tick(self,context,now):
    """Carry a list of actions forward: the next step when the one before is done, and at the end, or as soon
        as a step fails, one stage direction that tells them what happened."""
    step=self.step
    if not step or not self._here(context):
        return
    if step['finished'] is None and self._in_fight(context):
        if getattr(self.bridge,'last_attempt',None):
            self.bridge.last_attempt=None  # what they had their hand on is not reported a second time, as a failed try
        self._plan_end(context,'broke off because a fight began')
        return
    if step['finished'] is None:
        state,said=self._step_state(step,context,now)
        if state=='running':
            return
        step['finished']=(state,said)
    state,said=step['finished']
    if state!='done' and getattr(self,'area_sweep_active',False):
        tid=(step.get('intent') or {}).get('target_id')
        if tid is not None:
            if getattr(self,'area_sweep_ids',None) is None:
                self.area_sweep_ids=set()
            self.area_sweep_ids.add(tid)
    if (state=='done' or getattr(self,'area_sweep_active',False)) and self.plan:
        self.plan_done.append(said)
        following=self.plan.pop(0)
        words=self._step_words(following,context)
        try:
            self._hold_reflex_for(following)
            action=self.bridge.intent(following)
        except ValueError as error:
            self.plan.insert(0,following)
            self._plan_end(context,'could not '+words+': '+why_not(str(error)[:120]))
            return
        if following['kind']=='hand_back':
            self._handed_back(following.get('skill'))
        if following['kind']=='wait':
            self.explicit_wait=True
        elif following['kind']=='follow':
            self.explicit_wait=False
        self.intent=following
        self.step=self._plan_step(following,context,time.monotonic())  # from when the game had it, not from before it was asked
        self._set(last_action='Next: '+words+'. '+action)
        return
    if state=='done':
        self.plan_done.append(said)
        self._plan_end(context,None)
    else:
        self._plan_end(context,said)


def _plan_end(self,context,failure):
    """The list is over. They are told once, as the game showed it: what they did, and if a step failed, that
        and what was left undone because of it."""
    left=[self._step_words(step,context) for step in self.plan]
    done=list(self.plan_done)
    self._plan_drop()
    told='You '+'. Then you '.join(done+([failure] if failure else []))+'.'
    if failure and left:
        told+=' So you left the rest undone: '+'; then '.join(left)+'.'
    asks=None
    if self.task:
        goal=self.task['goal']
        more_sweep=bool(
            getattr(self,'area_sweep_active',False)
            and unchecked_unlocked_containers(context.get('nearby'),exclude_ids=getattr(self,'area_sweep_ids',()))
            and self.profile.task_round(done)<TASK_ROUNDS
        )
        if failure and not more_sweep:
            self._task_end('a step failed')
            self.area_sweep_active=False
            told+=' That ends the job you had taken on ("'+goal+'").'
        elif getattr(self,'area_sweep_active',False) and not unchecked_unlocked_containers(context.get('nearby'),exclude_ids=getattr(self,'area_sweep_ids',())):
            self._task_end('all unlocked containers here were checked')
            self.area_sweep_active=False
            told+=' That checks all the unlocked containers around here, ending your job ("'+goal+'").'
        elif self.profile.task_round(done)>=TASK_ROUNDS:
            self._task_end('it had gone on long enough')
            told+=' You have been at your job ("'+goal+'") a good while now: leave it there.'
        else:
            told+=(' '+TASK_MARK+' "'+goal+'". If there is more to do toward it, set the next steps now and give "task" '
                   'again; if it is done, or cannot be done, say so and give "task": null.')
            asks=' Tell your partner in a few words how it stands.'
    if failure:
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' '+failure+'.'+
                                  (' Left undone: '+'; then '.join(left)+'.' if left else ''),how='saw',
                                  module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
    self._set(last_action=('They '+failure+'.'+(' Left undone: '+'; then '.join(left)+'.' if left else '')) if failure
              else 'They did what they set out to do: '+'; then '.join(done)+'.')
    if not self.task and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
        self.intent=dict(kind='follow',target_id=None,skill=None)
    self.attempt_line=told  # put to them by _watch_attempt as soon as they are free to answer
    self.attempt_suffix=asks
    self.attempt_of_list=True


# A job they have taken on

def _task_end(self,why):
    """Their job is over. It goes into their record with how it ended."""
    task=self.profile.end_task()
    self.task=None
    if self.attempt_suffix:
        self._untold()  # they were about to be asked for its next steps: there are none to ask for now
    if not task:
        return
    self._tell(talking.job_notice(self.profile.snapshot()['name'],task['goal'],why))
    try:
        self._memory().append('noted',self.profile.snapshot()['name']+' had taken on a job ("'+task['goal']+'"). It ended: '+why+'.',
                              how='saw',module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _promise_after(self,intent,task,promised,settled):
    """What a reply does to their word (promise.py): one they had given is settled as the model says, where code
        can see it is so (doing it needs an action or a job set in this answer); one this reply gives that nothing in
        it carries out is kept, to be put in front of them until it is settled."""
    profile=self.profile.snapshot()
    name,played=profile.get('name') or '',float(profile.get('played') or 0)
    held=promises.clean(profile.get('promise'))
    acting=intent['kind']!='keep' or bool(task)
    if held:
        if settled=='taking_it_back':
            self._promise_end(promises.taken_back_words(name,held['what']),'said')
            held=None
        elif settled=='doing_it' and acting:
            self._promise_end(promises.kept_words(name,held['what']),'lived')
            held=None
    if not promised or promises.carried(promised,intent['kind']!='keep',task):
        return
    if held and held['what']!=promised['what']:
        self._promise_end(promises.not_kept_words(name,held['what']),'saw')   # a newer word takes its place
    self.profile.set_promise(dict(promised,said=played,module=self.state['context'].get('module') or ''))


def _promise_end(self,words,how):
    self.profile.set_promise(None)
    try:
        self._memory().append('noted',words,how=how,module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _maybe_promise_lapse(self,now):
    """A promise neither kept nor taken back for LAPSE_SECONDS of play was not kept: it goes into their record
        so, and is let go. Looked at every half minute."""
    if now-getattr(self,'promise_looked',float('-inf'))<30:
        return
    self.promise_looked=now
    profile=self.profile.snapshot()
    held=promises.clean(profile.get('promise'))
    if held and float(profile.get('played') or 0)-held['said']>=promises.LAPSE_SECONDS:
        self._promise_end(promises.not_kept_words(profile.get('name') or '',held['what']),'saw')


def _task_after(self,message,intent,task,read):
    """What a reply does to the job they are on. task: the goal the reply gave, or None. Returns whether they
        are on a job now. Whether a line told them to stop is not read from its words: the reply says so by giving
        no task, and code takes that as an end only where it can be one."""
    own_line=not message.startswith('[')
    round_reply=message.startswith('[What happened') and TASK_MARK in message
    if self.task:
        if round_reply and (task is None or intent['kind']=='keep'):
            # Told how their last steps went, they gave the job up or set no further step toward it.
            self._task_end('they said it was done' if task is None else 'they set no further step')
            self.area_sweep_active=False
            if intent['kind']=='keep' and not getattr(self,'explicit_wait',False) and self.intent['kind'] not in ('follow','wait'):
                self.intent=dict(kind='follow',target_id=None,skill=None)
            return False
        if task and (not own_line or intent['kind']=='keep' or task==self.task['goal']):
            return True   # still on it
        if task is None and not (own_line and (intent['kind']!='keep' or read=='direct')):
            return True   # plain talk, or something the world told them: the job stands
        self._task_end('their partner gave a new order' if intent['kind'] not in ('keep','wait') else 'their partner had them stop')
    if task and own_line and intent['kind'] in SAFE_KINDS+('keep',) and self.bridge.guest:
        self.task=self.profile.begin_task(task,self.state['context'].get('module') or '')
        self._tell(talking.job_notice(self.profile.snapshot()['name'],self.task['goal']))
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' took on a job: "'+self.task['goal']+'".',how='saw',
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        if intent['kind']=='keep':
            # They said yes and named the job, and set no step (seen on the free model: "I'll keep moving
            # between the footlocker and Trask", with nothing to carry out). They are asked for the first ones.
            # (Asked so, the free model once more said it was starting and set nothing; so the asking now says
            # what a step is. That wording has not been seen to work.)
            self.attempt_line=('You have taken on a job and not yet begun it. '+TASK_MARK+' "'+self.task['goal']+'". Set its '
                               'first steps now: an intent other than keep, on something listed under "nearby", with '
                               'what follows it under "then"; and give "task" again. If you will not do it after all, '
                               'say so and give "task": null.')
            self.attempt_suffix=' Tell your partner in a few words what you are starting with.'
            self.attempt_of_list=True
        return True
    return False


def _hold_reflex_for(self,intent):
    """A thing being handed back is taken out of their hand first: the empty-hand reflex is held off a while, or it
        takes the thing up again before it can go across (seen in a hidden game, 2026-11-15: "they have it on")."""
    if intent.get('kind')=='hand_back':
        self.armed_after=max(getattr(self,'armed_after',0),time.monotonic()+HAND_BACK_SECONDS)


def _carry_out_held(self,context,now):
    """What they agreed to do while their body was away (a scene of the game's own) or the game was paused is done
        as soon as they can; if the moment has passed, or something else has been asked of them since, it is let go
        and they are told. Seen in a hidden game, 2026-11-15: asked to open a footlocker as Trask's lesson took them
        out of the world for a moment, they said "Opening it now" and nothing was ever done."""
    if not self.held_intent or not context.get('connected') or not context.get('actions_allowed'):
        return
    intent,at=self.held_intent
    self.held_intent=None
    stance=(self.intent or {}).get('kind') in ('follow','wait')
    if self.intent is not intent and not (stance and intent['kind'] in ('gift','hand_back')):
        # Something else has been asked of them since: that stands instead. Keeping on at their partner's side is
        # not something else: seen in a hidden game, 2026-11-16, a medpac held for the other companion (away for a
        # moment) was let go when the next answer said to keep following, and never given.
        return
    words=self._step_words(intent,context)
    if now-at>HELD_SECONDS:
        self.attempt_line='You meant to '+words+', but the moment passed before you could, and it was not done.'
        self.attempt_of_list=False
        return
    try:
        self._hold_reflex_for(intent)
        action=self.bridge.intent(intent)
    except ValueError as error:
        if str(error).startswith(AWAY_REFUSALS):
            self.held_intent=(intent,at)  # away again: tried again once they are back
            return
        self.attempt_line='You went to '+words+', but it could not be done: '+why_not(str(error)[:120])+'.'
        self.attempt_of_list=False
        self._set(last_action='Could not do it: '+str(error)[:120])
        return
    if action.startswith(HELD_ACTIONS):
        self.held_intent=(intent,at)  # still held back: tried again on the next look
        return
    if intent['kind']=='hand_back':
        self._handed_back(intent.get('skill'))
    else:
        self._set(last_action=action)


def _carried_name(self,tpl):
    # What they carry, what they have on, or (once it has gone across) what their partner now holds: the game's
    # name for it, never its template (seen in a hidden game, 2026-11-15: "handed g_w_blstrpstl001").
    gear=self.state.get('gear') or {}
    known=list(gear.get('bag') or [])+[s.get('item') or {} for s in gear.get('slots') or []]+list(self.state.get('host_items') or [])
    return next((i.get('name') for i in known
                 if str(i.get('tpl') or '').lower()==str(tpl or '').lower() and i.get('name')),
                (getattr(self,'item_names',None) or {}).get(str(tpl or '').lower()) or tpl or 'it')


def _handed_back(self,tpl):
    """They handed their partner a thing they carried: it goes into their record, and what they carry is read again."""
    name,thing=self.profile.snapshot()['name'],self._carried_name(tpl)
    self.gear_tick_seen=None
    self.last_bag=float('-inf')
    self._set(last_action=name+' handed you '+thing+'.')
    self.profile.passed_over('to_partner',what=thing,how='handed')
    try:
        self._memory().append('noted',name+' handed '+thing+' to their partner.',how='saw',module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _hand(self,tpl):
    """The player hands them a thing from their own pack: the game moves it, they owe a little for it, and it
        goes into their record. Returns what it is called. Raises ValueError with the reason when it cannot be."""
    if not self.bridge.host or not self.bridge.guest:
        raise ValueError('Connect the character first.')
    held=next((i['name'] for i in (self.state.get('host_items') or []) if i['tpl']==tpl),tpl)
    self.bridge.give(tpl)
    self.last_bag=float('-inf')
    self.handed_at=time.monotonic()
    self.handed_tpl=tpl
    self._set(error='',last_action='You handed them something. What they do with it is '+
              ('up to them.' if self.profile.snapshot().get('equipment','companion')=='companion' else 'up to you.'))
    try:
        self.profile.owe('to_partner',1,'They gave you '+held+'.')
        self.profile.passed_over('to_them',what=held,how='handed')
        self._memory().append('noted','The player handed '+self.profile.snapshot()['name']+' '+held+'.',how='saw',
                              module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    return held


def _hand_on_screen(self,row):
    """A thing chosen on the conversation screen is handed over, and the screen says what came of it. Where the
        player chooses what they wear, a thing handed over that can be worn is put on: that is the choice made."""
    name=self.profile.snapshot()['name']
    try:
        held=self._hand(row['tpl'])
    except ValueError as error:
        return self._show_give(0,'('+str(error)[:140]+')')
    worn=''
    if self.profile.snapshot().get('equipment','companion')=='player':
        try:
            # The game hands it over a moment after it says it will (seen in a hidden game, 2026-11-14: their
            # bag was read before the thing was in it, and nothing was put on).
            item,deadline=None,time.monotonic()+4
            while item is None and time.monotonic()<deadline:
                gear=self.bridge.gear() or {}
                item=next((i for i in wearable(gear) if i['tpl'].lower()==row['tpl'].lower()),None)
                if item is None:
                    time.sleep(0.25)
            if item and type(item['slots'][0]) is int:
                # Put on once the conversation is over: with its screen up the game refuses the change (seen
                # in a hidden game, 2026-11-14: "The host refused that change").
                self.to_wear.append(item['tpl'])
                worn='They will put it on.'
        except (ValueError,RuntimeError,AttributeError,KeyError,IndexError,TypeError):
            pass  # handed over all the same; what they wear stays as it was
    return self._show_give(0,talking.handed_line(name,held,worn))
