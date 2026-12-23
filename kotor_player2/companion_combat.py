"""Companion combat. Methods share the active Controller instance."""
import time
from .build import wearable
from . import heal
from . import prep
from . import scout
from . import loyalty as loyalties
from . import fight as fighting
from . import discipline as disciplines
from .companion_rules import (
    LOYALTY_RETRY, WEAR_AGAIN, WEAR_TRIES,
)


def _fight_mode(self,context):
    """How they fight is asked of the game whenever it may have been lost: with all they have (the game's own
        companion brain chooses their feats, powers and grenades in a fight) or plain attacks only. A new body
        (another area, coming back from a scene) is asked again; so is a change of the player's setting."""
    ask=getattr(self.bridge,'auto_fight',None)
    body=(context.get('own') or {}).get('id')
    if ask is None or body is None or self.state['mode']=='off' or not context.get('connected'):
        return
    if time.monotonic()<self.fight_pause:
        return
    profile=self.profile.snapshot()
    mask=fighting.holds(profile.get('fight_style'),profile.get('heals',True))|disciplines.holds(self._own_alignment())
    wanted=(body,bool(profile.get('fights',True)),mask)
    if wanted==self.fight_set:
        return
    hold=getattr(self.bridge,'brain_holds',None)
    if wanted[1] and hold is not None:
        hold(body,mask)   # an engine that cannot hold anything back fights with all they have, as before
    if ask(wanted[1]):
        self.fight_set=wanted


def _maybe_style(self,context,now):
    """Their way of fighting is theirs to state: once, and again when what they can do has changed (fight.py).
        A small call of its own; until it is answered the game uses what they have."""
    if self.style_future is not None:
        if not self.style_future.done():
            return
        future,self.style_future=self.style_future,None
        try:
            style=future.result()
        except Exception as error:
            self._set(last_action='How they fight was not stated: '+str(error)[:120])
            return
        has_powers=bool((context.get('own_sheet') or {}).get('powers'))
        if not has_powers and isinstance(style,dict):
            # Said with no powers to their name, a word about the Force decides nothing: it is left open until they
            # have some, and asked again then. Seen with Player2 answering on Haiku, 2026-11-15: "I don't reach for
            # the Force", said at level one, kept forty-four powers unused at level twenty.
            style=dict(style,powers=True)
        prev_style=self.profile.snapshot().get('fight_style')
        kept=self.profile.set_fight_style(style)
        line=fighting.style_line(self.profile.snapshot()['name'],kept,powers=has_powers)
        lesson=getattr(self,'style_after_lesson',None)
        if lesson:
            self.style_after_lesson=None
            line+=' They thought it over after the duel with '+(lesson.get('against') or 'the one they fought')+'.'
        same_style=bool(prev_style) and not lesson and all(prev_style.get(w)==kept.get(w) for w in ('feats','powers','grenades'))
        if not same_style:
            try:
                self._memory().append('noted',line,how='said',module=context.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(last_action=line)
        return
    profile=self.profile.snapshot()
    own=context.get('own_sheet')
    if (self.state['mode']!='player2' or not profile.get('game_client_id') or not profile.get('sheet') or not own
            or not context.get('connected') or not profile.get('fights',True) or getattr(self.bridge,'brain_holds',None) is None
            or context.get('fighting') or now-self.style_tried<60):
        return
    seen=fighting.stamp(own,self.state.get('gear'))
    if profile.get('fight_style') and seen==self.style_stamp:
        return
    if profile.get('fight_style') and self.style_stamp is None:
        self.style_stamp=seen     # stated in an earlier sitting: kept until what they can do changes
        return
    self.style_stamp,self.style_tried=seen,now
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'choose_style'):
        return
    self.style_future=self.life_executor.submit(client.choose_style,profile,own,self.state.get('gear') or None)


def _fight_used(self,context):
    """What the game queued for them while a fight lasted is read from the game, and goes into their record
        when it is over, so that they know what they did."""
    read=getattr(self.bridge,'own_actions',None)
    body=(context.get('own') or {}).get('id')
    for item in (self.state.get('gear') or {}).get('bag') or []:
        if isinstance(item,dict) and item.get('tpl') and item.get('name'):
            self.item_names[str(item['tpl']).lower()]=item['name']
    if context.get('fighting') and read is not None and body is not None:
        if self.fight_used_now is None:
            self.fight_used_now=dict(feats=set(),powers=set(),items=set())
        now_used=fighting.named(read(body),context.get('own_sheet'),self.state.get('gear'),self.item_names)
        for key in self.fight_used_now:
            self.fight_used_now[key]|=now_used[key]
    elif not context.get('fighting') and self.fight_used_now is not None and context.get('connected'):
        used,self.fight_used_now=self.fight_used_now,None
        name=self.profile.snapshot()['name']
        line=fighting.used_line(name,used,told=True)
        if line:
            try:
                # The game's names for what they used go with it, for the level-up choice (arms.fight_now).
                self._memory().append('noted',line,how='saw',module=context.get('module') or '',
                                      source=dict(named=fighting.used_line(name,used)))
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])


def _maybe_scout(self,context,now):
    """Zero-call hazard spotter (scout.py): mark a newly spotted mine/trap once in 3D space."""
    ping=getattr(self.bridge,'ping_at',None)
    if ping is None or self.state['mode']=='off':
        return
    hazard=scout.spot_hazard(self.scout_state,context,now)
    if not hazard or not ping(hazard['pos']):
        return
    name=self.profile.snapshot()['name']
    self._tell(scout.spot_notice(name,hazard))
    self._loyal_note(scout.spot_record(name,hazard),context)


def _maybe_force_heal(self,context,now):
    """Between fights, when 'heals' is on and they know Cure or Heal with Force points to spare, they mend a
        hurt partner or themselves (at or below three-quarters health) before spending finite medpacs (prep.py)."""
    use=getattr(self.bridge,'use_power',None)
    if self.duel or getattr(self.bridge,'last_duel',None):
        return
    if use is None or self.state['mode']=='off' or now<self.force_heal_after or not self.profile.snapshot().get('heals',True):
        return
    own=context.get('own_sheet') or getattr(self.bridge,'own_sheet',None)
    found=prep.force_recovery(context,own,self._arms_facts())
    if not found:
        return
    power,whom=found
    self.force_heal_after=now+prep.FORCE_HEAL_AGAIN
    self.heal_after=max(self.heal_after,now+heal.AGAIN)
    accepted,reason=use(power['id'],None if whom['own'] else whom['id'])
    if accepted is False:
        self._set(last_action='They went to use '+power['name']+' and the game refused it: '+(reason or 'no reason given')+'.')
        return
    self._healed(whom,power['name'],context)


def _watch_prep(self,context):
    """Record any out-of-combat prep item or Force power used on a turn or in a plan."""
    pending=getattr(self.bridge,'last_preps',None)
    if not pending:
        single=getattr(self.bridge,'last_prep',None)
        if not single:
            return
        pending=[single]
    self.bridge.last_prep=None
    self.bridge.last_preps=[]
    own_name=self.profile.snapshot()['name']
    leader=context.get('leader') or {}
    for done in pending:
        if done.get('kind')=='use_item':
            self.gear_tick_seen=None
            self.last_bag=float('-inf')
        body=context.get('own') if done.get('own') else (leader if done.get('target_id')==leader.get('id') else None)
        line=prep.record_use(own_name,done['name'],None if done.get('own') else done.get('target_name'),body=body)
        try:
            people=[done['target_name']] if done.get('target_name') else []
            self._memory().append('noted',line,how='saw',people=people,module=context.get('module') or '')
            if done.get('healing') and not done.get('own') and done.get('target_id')==leader.get('id'):
                self.profile.owe('by_partner',1,prep.cause_use(done['name'],body=leader))
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])


def _maybe_heal(self,context,now):
    """One of the two is badly hurt and they carry something that heals: they use it (heal.py). A reflex, as the
        game's own companions have it; what they did goes into their record. A thing that was used and left the
        wound as it was is not used again. Where the game's brain fights for them it sees to wounds too, so it is
        given a moment first; a wound it saw to with something of theirs is recorded as their doing all the same."""
    use=getattr(self.bridge,'use_item',None)
    if self.duel or getattr(self.bridge,'last_duel',None):
        return   # in a duel nobody can die of, a wound is part of the fight and not a thing to be seen to
    if use is None or self.state['mode']=='off' or not context.get('connected') or not context.get('actions_allowed'):
        return
    whom=heal.who(context)
    carried=heal.healing(self.state.get('gear'))
    watched=self.heal_since
    if watched and (not whom or whom['own']!=watched[0]):
        # The wound they were watching is no longer one. If something of theirs that heals is gone, the game's
        # brain used it for them: that is theirs to know.
        self.heal_since=None
        if sum(i.get('stack',1) for i in carried)<watched[3]:
            self._healed(watched[2],watched[4],context)
    if now<self.heal_after or not self.profile.snapshot().get('heals',True):
        return
    tried,self.heal_tried=self.heal_tried,None
    if tried:
        thing,key,was=tried
        seen=heal.state_of(context.get(key))
        if seen and 0<seen[1]<=was:
            self.heal_useless.add(thing)
    things=[item for item in carried if item['tpl'].lower() not in self.heal_useless]
    if not whom or not things:
        return
    item=things[0]
    called=item.get('name') or 'a medpac'
    if (self.fight_set and self.fight_set[1]) or time.monotonic()<self.fight_pause:
        # The game's brain fights for them and sees to wounds itself, theirs and their partner's. Seen in a
        # hidden game, 2026-11-14: it and this each used a medpac on the one wound. It is given a moment first.
        if self.heal_since is None:
            self.heal_since=(whom['own'],now,whom,sum(i.get('stack',1) for i in carried),called)
        if now-self.heal_since[1]<heal.BRAIN_WAIT:
            return
    self.heal_since=None
    self.heal_after=now+heal.AGAIN
    if self.fight_set and self.fight_set[1] and getattr(self.bridge,'auto_fight',None) and self.bridge.auto_fight(False):
        # While they use it themselves the game's brain is off duty, and is asked back after. Seen in a hidden
        # game, 2026-11-14: called to its round by their doing something, it used a second one on a wound whose
        # mending had not yet shown.
        self.fight_set=None
        self.fight_pause=time.monotonic()+heal.HOLD
    accepted,reason=use(item['tpl'],None if whom['own'] else whom['id'])
    if accepted is False:
        self._set(last_action='They went to use '+called+' and the game refused it: '+(reason or 'no reason given')+'.')
        return
    self.heal_tried=(item['tpl'].lower(),'own' if whom['own'] else 'leader',whom['hp'])
    self.gear_tick_seen=None    # what they carry has changed: read again
    self._healed(whom,called,context)


def _maybe_loyalty(self,context,now):
    """Loyalty moments (approved idea 7, loyalty.py): coming into the high or the low band of trust, they settle,
        once, how far they would go for their partner. Back in the middle, it is over, and their record says so. It
        shows in what they say; the game's own combat AI does their fighting, whatever they think of their partner."""
    if self.loyalty_pending and self.loyalty_pending[0].done():
        future,whose,which,epoch=self.loyalty_pending
        self.loyalty_pending=None
        try:
            got=future.result()
            profile=self.profile.snapshot()
            if epoch!=self.epoch or profile['name']!=whose:
                raise ValueError('the game stands elsewhere now')
            if loyalties.band((profile.get('bond') or {}).get('trust'))!=which:
                raise ValueError('their trust has moved on since')
            self.profile.set_loyalty(which,got['yes'],got['why'])
            self._loyal_note(loyalties.stance_line(whose,self._partner_name(),which,got),context)
        except Exception as error:
            self._set(last_action='They settled nothing about how far they would go: '+str(error)[:120])
    if self.loyalty_pending or self.state['mode']!='player2':
        return
    profile=self.profile.snapshot()
    if not profile['game_client_id'] or not profile.get('sheet') or not profile.get('introduced'):
        return
    trust=(profile.get('bond') or {}).get('trust')
    which=loyalties.band(trust)
    stance=profile.get('loyalty')
    if which=='middle':
        if stance:
            # Out of the band it was settled for: won back from the low one, or no longer trusted that far.
            self.profile.set_loyalty(None,None)
            self._loyal_note(loyalties.ended_line(profile['name'],self._partner_name(),stance['band']),context)
        return
    if (stance and stance.get('band')==which) or now-self.loyalty_tried<LOYALTY_RETRY:
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'loyalty_stance'):
        return
    self.loyalty_tried=now
    self.loyalty_pending=(self.life_executor.submit(client.loyalty_stance,profile,which,self._partner_name(),trust),
                          profile['name'],which,self.epoch)


def _loyal_note(self,line,context):
    self._set(error='',last_action=line)
    try:
        self._memory().append('noted',line,how='saw',module=context.get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _healed(self,whom,called,context):
    """They used something that heals on one of the two: it goes into their record, and their partner owes them
        for it when it was their partner."""
    name=self.profile.snapshot()['name']
    self._set(error='',last_action=heal.record(name,called,whom))
    try:
        self._memory().append('noted',heal.record(name,called,whom),how='saw',module=context.get('module') or '')
        if not whom['own']:
            self.profile.owe('by_partner',1,heal.cause(called,whom))
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])


def _wear_handed(self,context):
    """What the player handed them to put on is put on, as soon as they are free to act."""
    if not self.to_wear or not context.get('actions_allowed') or not context.get('connected',True) or not self.bridge.guest:
        return
    now=time.monotonic()
    if now<getattr(self,'wear_after',0):
        return
    handed,self.to_wear=self.to_wear,[]
    for entry in handed:
        tpl,tries=entry if isinstance(entry,tuple) else (entry,0)
        try:
            gear=self.bridge.gear() or {}
            item=next((i for i in wearable(gear) if i['tpl'].lower()==tpl.lower()),None)
            if item and type(item['slots'][0]) is int:
                self._player_equips(dict(tpl=item['tpl'],slot=item['slots'][0]))
                if not self.state.get('last_action','').startswith('You chose for them') and tries<WEAR_TRIES-1:
                    self.to_wear.append((tpl,tries+1))   # the game let it go by: once more, a little later
                    self.wear_after=now+WEAR_AGAIN
        except (ValueError,RuntimeError,AttributeError,KeyError,IndexError,TypeError) as error:
            self._set(last_action='What you handed them could not be put on: '+str(error)[:120])
