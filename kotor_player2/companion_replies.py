"""Companion replies. Methods share the active Controller instance."""
import time
from .budget import OverBudget
from . import force_bond
from . import jedi
from . import scout
from . import stealth
from .persona import INTRODUCTION, why_not
from .playtest_guard import is_area_loot_order, unchecked_unlocked_containers
from . import promise as promises
from .player2 import SAFE_KINDS, Player2Error, take_task, take_then, validate_decision
from .companion_rules import (
    APPRAISE_AGAIN_SECONDS, APPRAISE_KEEP_SECONDS, AWAY_REFUSALS, HELD_ACTIONS, TASK_MARK,
    TOLD_IF_REFUSED,
)


def _finish(self):
    if not self.pending or not self.pending[0].done():
        return
    future,epoch,message=self.pending
    self.pending=None
    self._thinking_noticed=False
    self._set(busy=False)
    if isinstance(message,tuple) and message[0] in ('gear','level') and (
            not self.bridge.guest or self.state['mode']=='off'):
        return  # they left the game while they were deciding; nothing is done for a seat that is not theirs
    if isinstance(message,tuple) and message[0]=='stand':
        try:
            stand=self.profile.set_alignment(future.result())
            self._set(error='',last_action='They said where they stand between light and dark: '+str(stand['value'])+' of 100.')
        except Player2Error as error:
            self._set(last_action='They could not be asked where they stand ('+str(error)[:80]+').')
        return
    if isinstance(message,tuple) and message[0]=='nature':
        try:
            nature=self.profile.set_nature(future.result())
            self._set(error='',last_action='They said what their temperament is: '+nature['temperament'].replace('_','-')+'.')
        except Player2Error as error:
            self._set(last_action='They could not be asked how they take things ('+str(error)[:80]+').')
        return
    if isinstance(message,tuple) and message[0]=='thread':
        try:
            written=future.result()
        except Player2Error as error:
            self._set(last_action='What lies behind their past could not be written ('+str(error)[:80]+').')
            return
        if epoch==self.epoch and self.profile.set_thread(written):
            self._set(error='',last_action='What lies behind their past is written. Nobody is shown it.')
        return
    if isinstance(message,tuple) and message[0]=='goal':
        try:
            why=future.result()
        except Player2Error as error:
            self._set(last_action='They could not be asked what they have set their heart on ('+str(error)[:140]+').')
            return
        if epoch==self.epoch:   # not someone written since they were asked
            self._goal_given(*message[1:],why=why) if False else self._goal_given(message[1],why,message[2],message[3])
        return
    if isinstance(message,tuple) and message[0]=='appraise':
        try:
            self._take_appraisal(message[1],future.result())
        except Player2Error as error:
            if isinstance(error,OverBudget) and error.minute and epoch==self.epoch and 'asked' in message[1]:
                # Only the minute's room turned it away (seen 2026-11-19: a fight's view lost so): it is asked again
                # once there is room, until the moment has passed.
                now=time.monotonic()
                self.appraise_again=dict(seen=message[1],epoch=epoch,at=now+APPRAISE_AGAIN_SECONDS,
                                         until=message[2] if len(message)>2 else now+APPRAISE_KEEP_SECONDS)
            self._set(last_action='They formed no view of what just happened ('+str(error)[:140]+').')
        return
    if isinstance(message,tuple) and message[0]=='opening':
        if self.bridge.guest and self.state['mode']=='player2':
            try:
                self._take_opening(message[1],future.result())
            except Player2Error as error:
                if message[1].get('kind')=='ship' and self.company is not None:
                    self.company.release_ship_talk(self.profile.snapshot()['name'])
                    asked=getattr(self,'ship_asked',None)
                    if asked and not getattr(error,'answered',False):
                        # Turned away with no answer (seen 2026-11-17: the minute's calls full as they came
                        # aboard): the boarding is not used up. They try again once they have settled again.
                        self.ship_boarding,self.ship_mark=(asked[0],time.monotonic()),asked[1]
                    self.ship_asked=None
                self._set(last_action='They had something on their mind and did not say it ('+str(error)[:80]+').')
        elif message[1].get('kind')=='ship' and self.company is not None:
            self.company.release_ship_talk(self.profile.snapshot()['name'])
        return
    if isinstance(message,tuple) and message[0]=='gear':
        try:
            picked,note=future.result(),''
        except Player2Error as error:
            picked,note=None,' Player2 could not be asked ('+str(error)[:80]+').'
        self._take_gear(message[1],picked,note)
        return
    if isinstance(message,tuple) and message[0]=='jedi_class':
        try:
            picked_cls=future.result()
        except Exception:
            picked_cls=None
        own_now=(self.state.get('context') or {}).get('own_sheet')
        cid=(picked_cls or {}).get('class_id') or jedi.fallback_jedi_class(own_now)
        upd=jedi.clean_state(self.profile.snapshot().get('jedi'))
        upd.update(chosen_class=cid,
                   adopt_lightsaber=bool((picked_cls or {}).get('adopt_lightsaber',True)),
                   chosen_why=str((picked_cls or {}).get('why') or ''))
        self.profile.set_jedi_state(upd)
        self.last_level_try=float('-inf')
        return
    if isinstance(message,tuple) and message[0]=='level':
        try:
            picked,note=future.result(),''
        except Player2Error as error:
            # Without the model they still level, on the game's own picks, and that is said.
            picked,note=None,' Player2 could not be asked ('+str(error)[:80]+'), so these are the recommended picks.'
        self._take_level(message[1],picked,note)
        return
    if isinstance(message,tuple) and message[0]=='jedi_lesson':
        self._finish_jedi_lesson(future,epoch,message[1])
        return
    if isinstance(message,tuple) and message[0] in ('jedi_probe','jedi_trial_meditate'):
        jedi.finish_pending(self,message[0],future,epoch,message[1])
        return
    if isinstance(message,tuple) and message[0] in ('bond_offer','bond_checkin'):
        force_bond.finish_pending(self,message[0],future,epoch,message[1])
        return
    if isinstance(message,tuple) and message[0]=='part_ways':
        self._finish_part_ways(future,epoch,message[1])
        return
    if isinstance(message,tuple):
        self._finish_creation(future,epoch,message[1],message[2])
        return
    if epoch!=self.epoch or self.state['mode']!='player2':
        self._talk_over()
        self._set(last_action='Discarded a stale decision after control/settings changed.')
        return
    try:
        result=future.result()
    except Exception:
        self._talk_over()  # no answer came: the conversation screen is not left waiting for one
        raise
    slim_answer=bool(result.pop('_slim',False)) if isinstance(result,dict) else False
    options=result.pop('options',None) if isinstance(result,dict) else None
    inner=result.pop('inner',None) if isinstance(result,dict) else None  # what they kept to themselves
    delivery=result.pop('delivery','') if isinstance(result,dict) else ''
    then=take_then(result)  # the steps after the intent, if any: checked here too, whoever made the answer
    task=take_task(result)  # and the job they say they are on
    ping_id=scout.take_ping(result)  # optional 3D world ping for a nearby object (scout.py)
    promised,settled=promises.take(result)  # and what they said they would do (promise.py)
    decision=validate_decision(result)
    self._play_clock(time.monotonic(),save=True)  # the line is kept with the time it was said
    before=self.profile.snapshot()
    own_line=bool(inner) and not message.startswith('[')
    read=self.attempt_read[1] if self.attempt_read and self.attempt_read[0]==message else None
    claimed=bool(self.attempt_read and self.attempt_read[0]==message and self.attempt_read[2])
    if own_line:
        inner=self._clamp_inner(before,inner,read=read,claimed=claimed)
    post_client=self._post_turn_client(before) if slim_answer and not inner and not message.startswith('[') else None
    self.profile.record_turn(message,decision['reply'],decision['remember'],decision['build'],None if post_client is not None else inner,where=self._where())
    self._maybe_told(decision['reply'])
    self.last_spoken=time.monotonic()
    if post_client is not None:
        coerced=False
        self._schedule_post_turn(post_client,before,message,decision['reply'],decision['intent'],before.get('played'))
    else:
        coerced=self._note_yes(message,decision['intent'],decision['reply'])
        if coerced:
            then,task=[],None  # made to: they do the one thing that was demanded, and nothing more
        if inner and not message.startswith('['):
            self._move_bond(inner,message,claimed,read=read)  # only the player's own lines; what the world does is not their doing
        self._weigh_talk(message,inner)
        self._life_after(message,decision['reply'],read)
    if message==INTRODUCTION:
        self.profile.mark_introduced()
        if decision['intent']['kind']=='keep' and self.intent['kind']=='wait' and not getattr(self,'explicit_wait',False):
            self.intent=dict(kind='follow',target_id=None,skill=None)
    self._remember_turn(message,decision)
    intent=decision['intent']
    # Area container sweep: when asked to search/explore an area or room for gear/containers and the companion
    # commits to checking an unlocked container (or picks a non-container placeable like Workbench), queue visible unchecked unlocked boxes.
    round_sweep=bool(getattr(self,'area_sweep_active',False) and message.startswith('[What happened') and TASK_MARK in message)
    if not coerced and (is_area_loot_order(message) or round_sweep) and intent['kind'] in ('interact','approach'):
        near_list=self.state['context'].get('nearby') or []
        picked_obj=next((x for x in near_list if x.get('id')==intent.get('target_id')),None)
        exclude=set() if is_area_loot_order(message) else (getattr(self,'area_sweep_ids',None) or set())
        if not (picked_obj and picked_obj.get('container') and not picked_obj.get('locked') and not picked_obj.get('empty')) and (picked_obj is None or picked_obj.get('type')=='placeable'):
            cands=sorted(unchecked_unlocked_containers(near_list,exclude_ids=exclude),key=lambda x:(x.get('dist') if isinstance(x.get('dist'),(int,float)) else 9999.0))
            if cands:
                intent=dict(kind='interact',target_id=cands[0]['id'],skill=None)
                decision['intent']=intent
                picked_obj=cands[0]
                then=[s for s in then if isinstance(s,dict) and any(x.get('id')==s.get('target_id') and x.get('container') and not x.get('locked') and not x.get('empty') for x in near_list)]
        if picked_obj and picked_obj.get('container') and not picked_obj.get('locked'):
            if is_area_loot_order(message):
                self.area_sweep_ids=set()
            tried=getattr(self,'area_sweep_ids',None)
            if tried is None:
                self.area_sweep_ids=tried=set()
            planned={intent['target_id']}|{s.get('target_id') for s in then if isinstance(s,dict)}
            tried|=planned
            remaining=sorted(unchecked_unlocked_containers(near_list,exclude_ids=tried),key=lambda x:(x.get('dist') if isinstance(x.get('dist'),(int,float)) else 9999.0))
            while len(then)<2 and remaining:
                nxt=remaining.pop(0)
                then.append(dict(kind='interact',target_id=nxt['id'],skill=None))
                tried.add(nxt['id'])
            if is_area_loot_order(message) and (then or remaining):
                self.area_sweep_active=True
            if remaining and not task:
                task='search the area for gear'
                self.area_sweep_active=True
            elif not remaining and round_sweep:
                task=None
                self.area_sweep_active=False
    on_task=self._task_after(message,intent,task,read)
    self._promise_after(intent,task,promised,settled)
    if intent['kind']!='keep':
        if intent['kind']=='wait':
            self.explicit_wait=True
        elif intent['kind']=='follow':
            self.explicit_wait=False
        before_it=self.intent
        self.intent=intent
        self._plan_drop()  # a new action takes the place of whatever list was being carried out
        if not message.startswith('['):
            self._untold()  # and how any earlier step/list ended is no longer what their partner is waiting to hear
    action='Conversation only.'
    if ping_id and self.bridge.guest and hasattr(self.bridge,'ping_object'):
        marked=self.bridge.ping_object(ping_id,self.state['context'])
        if marked:
            action='Marked '+marked+' for you.'
    if self.bridge.guest and intent['kind']!='keep':
        try:
            self._hold_reflex_for(intent)
            action=self.bridge.intent(intent)
        except ValueError as error:
            if str(error).startswith(AWAY_REFUSALS):
                # Their body left for a scene of the game's own just as it was being done (seen in a hidden game,
                # 2026-11-15: a hand-back refused as "that player's character is not here"): done once they are back.
                self.held_intent=(intent,time.monotonic())
                action='Intent remembered; their body is away for a moment.'
            else:
                # What they meant to act on is no longer there: their answer took seconds to come, and the game
                # moved on. Seen in a hidden game, 2026-11-14: the fault stopped the reply from being said at all.
                # They still say what they said; nothing is done, and they go on as they were.
                self.intent=before_it
                action='Could not do it: '+str(error)[:120]
            if intent['kind']=='hand_back' and not action.startswith(HELD_ACTIONS):
                # They may have said "here you go": what the game made of it is told to them, so they put it right.
                self.attempt_line='You went to hand '+self._carried_name(intent.get('skill'))+' to your partner, but it could not be done: '+why_not(str(error)[:120])+'.'
                self.attempt_of_list=False
            elif intent['kind'] in TOLD_IF_REFUSED and not action.startswith(HELD_ACTIONS):
                # The same for a gift or a bout: seen in a hidden game, 2026-11-16, "Here's the medpac", refused,
                # and they went on as if it had been given.
                self.attempt_line='You went to '+self._step_words(intent)+', but it could not be done: '+why_not(str(error)[:120])+'.'
                self.attempt_of_list=False
        else:
            self.held_intent=(intent,time.monotonic()) if action.startswith(HELD_ACTIONS) else None
            if intent['kind']=='hand_back' and not self.held_intent:
                self._handed_back(intent.get('skill'))
            if intent['kind'] in ('use_item','use_power') and not self.held_intent:
                self._watch_prep(self.state['context'])
            if intent['kind']=='stealth' and not self.held_intent:
                stealth.watch(self,self.state['context'])
            if intent['kind']=='upgrade' and getattr(self.bridge,'bench_opening',None) and not message.startswith('['):
                self.bridge.bench_opening['asked']=message
            if intent['kind']=='shop' and getattr(self.bridge,'store_opening',None) and not message.startswith('['):
                self.bridge.store_opening['asked']=message
            if intent['kind']=='level_up':
                self.last_level_try=float('-inf')  # asked for: do not wait for the next slow check
            if (then or on_task) and intent['kind'] in SAFE_KINDS:
                # A job is carried forward even a single step at a time, so that they are told what came of it.
                action+=self._plan_begin(intent,then,time.monotonic())
    elif not self.bridge.guest:
        action='Preferences and conversation saved; companion not connected yet.'
    if decision['build'] and self.profile.snapshot()['actual_build']:
        action+=' Build preferences updated for future choices; no class respec was performed.'
    self._set(last_action=action,error='')
    if self.talk and self.talk.get('phase')=='answering' and self._show_exchange(decision['reply'],options or [],delivery=delivery,inner=inner):
        return  # the reply is on the conversation screen; it is not also put in the chat
    silent_task_step=bool(
        message.startswith('[What happened')
        and TASK_MARK in message
        and on_task
        and intent['kind'] in ('interact','approach','use_skill','stealth')
    )
    if self.bridge.guest and not silent_task_step:
        self._say(decision['reply'],delivery=delivery,inner=inner)
