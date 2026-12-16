"""Companion progression. Methods share the active Controller instance."""
import time
from .build import looked_over, worn, gear_line, gear_stamp, legal_gear_changes, legal_level_choice, level_line, plain_gear_changes, trained_in, wearable
from . import jedi
from . import arms
from . import discipline as disciplines
from .persona import past_companions, remember_past, resolve_creation
from .player2 import EMBED_MODEL, Player2Error
from . import talk as talking
from .recall import remember_for
from .companion_rules import (
    GEAR_SITUATION, LEVEL_NOT_NOW, LEVEL_RETRY_SECONDS, LEVEL_SITUATION, NOTES_NEWEST, SITUATION_MOST,
)


# Build: who they already were when the journey began

def _starting_choice(self,options):
    """Their skills and first feat at creation: their own choice, when Player2 plays them and
        level-ups are theirs. None leaves it to their skill priorities (engine.starting_choice)."""
    profile=self.profile.snapshot()
    if (self.state['mode']!='player2' or not profile['game_client_id'] or not profile.get('sheet')
            or profile.get('level_ups','companion')!='companion'):
        return None
    return self.client_factory(profile['game_client_id']).choose_level(profile,options,(),(),start=True)


def _note_start(self,existed):
    """Once, when their body is first made: what they came into the journey able to do goes into their record."""
    actual=self.profile.snapshot()['actual_build'] or {}
    if existed or not actual.get('starting'):
        return
    why=actual.get('starting_why') or ''
    try:
        name=self.profile.snapshot()['name']
        self._memory().append('level',name+' came into this journey already able. '+actual['starting']+
                              (' In their words: "'+why+'"' if why else ''),how='said' if why else 'saw',module='')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self._set(last_action=self.state['last_action']+' They start with: '+actual['starting'].partition(': ')[2])


# Build: who chooses at a new level

def _maybe_level(self,context,now):
    """A level is waiting. If the choice is the companion's, they make it: as themselves with
        Player2, or the game's Recommended picks without it. Tried at most every twenty seconds."""
    if (not context.get('level_up_available') or self.pending or self.unanswered or self.state['mode']=='off'
        or self.step is not None or self.plan or getattr(self,'attempt_line',None) or getattr(self.bridge,'last_attempt',None)
        or now-self.last_level_try<(LEVEL_RETRY_SECONDS if self.level_decided else 20)):
        return
    self.last_level_try=now
    profile=self.profile.snapshot()
    own=self.state['context'].get('own_sheet')
    jstate=jedi.clean_state(profile.get('jedi'))
    if jedi.companion_has_jedi_class(own) and jstate['status']!='jedi':
        jstate['status']='jedi'
        self.profile.set_jedi_state(jstate)
    want_jedi=jstate['status']=='unlocked' and not jedi.companion_has_jedi_class(own)
    jedi_cls=jstate['chosen_class'] if want_jedi and jstate['chosen_class'] in jedi.JEDI_BASE_CLASSES else None
    if want_jedi and jedi_cls is None:
        companion_picks=(profile.get('level_ups','companion')=='companion'
                         or jstate.get('class_chosen_by')=='companion')
        if not companion_picks:
            # Wait for the player to pick their Jedi class (on the conversation screen or panel)
            jedi_cls=jedi.JEDI_SENTINEL
        else:
            if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
                client=self.client_factory(profile['game_client_id'])
                if hasattr(client,'choose_jedi_class'):
                    align=self._own_alignment()
                    future=self.executor.submit(lambda:client.choose_jedi_class(profile,own=own,alignment=align))
                    self.pending=(future,self.epoch,('jedi_class',None))
                    self.last_think=now
                    self._set(busy=True,error='',last_action='They are choosing which Jedi path to walk.')
                    return
            jedi_cls=jedi.fallback_jedi_class(own)
            jstate['chosen_class']=jedi_cls
            self.profile.set_jedi_state(jstate)
    options=self._with_arms(self.bridge.level_options(class_id=jedi_cls) if jedi_cls is not None else self.bridge.level_options())
    if not options:
        return
    if options.get('level')==getattr(self,'level_done',None):
        return  # the level they just took: the game has not caught up yet
    decided=self.level_decided
    if decided and (decided[0]!=profile['name'] or decided[1]!=options.get('level')
                    or profile.get('level_ups','companion')!='companion'):
        self.level_decided=decided=None  # it was for another level or another person, or the player now decides
    if decided:
        self._take_level(decided[4] if len(decided)>4 and decided[4] else options,decided[2],decided[3])  # already decided: taken now, and not asked again
        return
    if profile.get('level_ups','companion')!='companion':
        # The player's call: the panel shows the choices and sends them back.
        if self.state.get('level_options')!=options:
            self._set(level_options=options,last_action='They have a level waiting for you to choose. '
                      'The choices are in the panel under "Their build".')
        return
    if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
        recent=[]
        try:
            recent=[e['text'] for e in reversed(self._memory().select(
                kinds=('fight','fell','arrival','opinion','conversation','level'),limit=10))]
        except Exception:
            pass  # a memory fault does not stop them levelling
        client=self.client_factory(profile['game_client_id'])
        gear=self.state.get('gear') or None

        def choose():
            asked=self._noted_for(client,profile,LEVEL_SITUATION)
            if own:
                return client.choose_level(profile,options,recent,asked,own=own,gear=gear)
            return client.choose_level(profile,options,recent,asked)
        future=self.executor.submit(choose)
        self.pending=(future,self.epoch,('level',options))
        self.last_think=now
        self._set(busy=True,error='',last_action='They have grown and are deciding what to get better at.')
    else:
        self._take_level(options,None,'')


def _noted_for(self,client,profile,situation):
    """What bears on a choice nobody prompted (night-run queue item 4): memories found by relevance to its
        situation, by meaning where Player2 is there and by words where not, and the newest of their own notes. Off
        the game loop. A memory fault leaves the newest notes alone."""
    newest=list(profile.get('memories') or [])[-NOTES_NEWEST:]
    mode=profile.get('long_memory','full')
    if mode=='off':
        return list(profile.get('memories') or [])[-8:]
    try:
        record=self._memory()
        now=record.last_played or 0
        try:
            got=remember_for(record,situation,now,mode=mode,embed=client.embed if mode=='full' else None,
                             model=EMBED_MODEL,index=self.vector_index)
        except (Player2Error,AttributeError):
            got=remember_for(record,situation,now,mode='keyword' if mode=='full' else mode)
        found=list(got.get('recalled') or [])[:SITUATION_MOST]
    except Exception:
        found=[]
    return found+[m for m in newest if not any(m in f for f in found)]


def _arms_facts(self):
    read=getattr(self.bridge,'fight_facts',None)
    try:
        return read() if read is not None else None
    except Exception:
        return None


def _with_arms(self,options):
    """The level's choices with what each feat is for, by the game's own tables and what they hold and carry
        (arms.py): notes for them to read, and the feats for a weapon they do not have, which are not taken."""
    facts=self._arms_facts() if options else None
    if not facts:
        return options
    own,gear=self.state['context'].get('own_sheet'),self.state.get('gear') or {}
    way=(self.profile.snapshot().get('discipline') or {}).get('arms')
    notes,wasted=arms.feat_notes(options,facts,own,gear,way)
    used=[]
    try:
        used=[(e.get('source') or {}).get('named') or e['text'] for e in self._memory().select(kinds=('noted',),limit=40)
              if e['text'].startswith('In that fight')][:3][::-1]
    except Exception:
        pass
    base_feat_choices = int(options['feats'].get('baseChoices', options['feats']['choices']))
    prefer=arms.preferred(options,facts,own,gear,way) if base_feat_choices > 0 else []
    due=arms.behind(options,facts,own,gear,way) if base_feat_choices > 0 else False
    if due:
        # Behind in how they fight: this level's feat is chosen among those that are for it,
        # without barring SW5e ability capstones that occupy their own bonus slot.
        wasted|={c['id'] for c in options['feats']['candidates'] if c['id'] not in prefer and c['id'] not in arms.ABILITY_CAPSTONE_FEATS}
    said,closed=arms.ability_notes(facts,gear)
    return dict(options,notes=notes,wasted=sorted(wasted),prefer=prefer,ability_notes=said,ability_barred=sorted(closed),
                fight_now=disciplines.rule(self.profile.snapshot().get('discipline'),self._own_alignment())+'\n'+arms.fight_now(facts,own,gear,used,due=due))


def _take_level(self,options,picked,note):
    choice,summary=legal_level_choice(options,picked)
    accepted,reason=self.bridge.take_level(choice)
    if not accepted and ('no level-up allowed' in reason or reason.replace(' ','_') in LEVEL_NOT_NOW):
        # The game is not letting a level be taken at this moment (a conversation or a fight on the host's
        # side), or this level is no longer waiting. Nothing went wrong. What they decided is kept and is
        # taken, without asking them again, when the game next offers this same level.
        self.level_decided=(self.profile.snapshot()['name'],options['level'],picked,note,options)
        self._set(level_options=None,error='',last_action='They have decided what to take at their new level and will take '
                  'it as soon as the game allows (not during a conversation or a fight).')
        return
    self.level_decided=None
    if not accepted and choice!=options['recommended']:
        # The host is the judge. If it refuses their picks, the game's own are offered instead.
        note=' The host refused their own picks ('+reason+'), so they took the recommended ones.'
        choice,summary=legal_level_choice(options,None)
        accepted,reason=self.bridge.take_level(options['recommended'])
    if not accepted:
        self._set(last_action='The host refused the level-up ('+reason+').')
        return
    self._set(level_options=None)
    self.level_done=options['level']
    self.last_level_try=float('-inf')  # another level may be waiting behind this one
    if options.get('class') in jedi.JEDI_BASE_CLASSES:
        jnow=jedi.clean_state(self.profile.snapshot().get('jedi'))
        if jnow['status']!='jedi':
            jnow['status']='jedi'
            self.profile.set_jedi_state(jnow)
            if jnow.get('adopt_lightsaber',True) and (self.profile.snapshot().get('discipline') or {}).get('arms')!='lightsaber':
                self.profile.set_discipline(dict(
                    arms='lightsaber',
                    why=jnow.get('chosen_why') or 'Now trained in the Force, a lightsaber is their weapon.',
                    chosen_by='them'))
            self.gear_considered=None
            self.style_seen=None
            try:
                fresh=self.bridge.sheet()
                if isinstance(fresh,dict):
                    self.bridge.own_sheet=fresh
                    if isinstance(self.state.get('context'),dict):
                        self.state['context']['own_sheet']=fresh
            except Exception:
                pass
    line=level_line(summary)
    why=picked.get('why','').strip() if isinstance(picked,dict) and summary['theirs'] else ''
    if not summary['theirs'] and not note:
        note=' These are the game\'s recommended picks.'
    try:
        name=self.profile.snapshot()['name']
        self._memory().append('level',name+' chose at a new level. '+line+(' Their reason: "'+why+'"' if why else ''),
                              how='said' if why else 'saw',module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self._set(error='',last_action=line+note)
    if why and self.bridge.guest:
        self._say(why)


# Build: who chooses what they wear

def _maybe_gear(self,now):
    """Keep the panel's view of their equipment current and, when what they could wear has
        changed and the choice is theirs, let them make it."""
    tick=getattr(self.bridge,'gear_tick',None)
    if tick is None:
        return
    if tick!=self.gear_tick_seen:
        seen=self.bridge.gear()
        if seen is False:
            return  # their body is away for a moment; ask again on the next look
        self.gear_tick_seen=tick
        self._set(gear=seen)
    if now-self.last_bag>5:
        self.last_bag=now
        self._set(host_items=self.bridge.host_items())
    gear=self.state.get('gear')
    if not gear:
        return
    self._never_empty_handed(gear,now)
    stamp=self._gear_stamp(gear)
    if stamp==self.gear_considered and not (self.gear_asked and not self.pending and not self.unanswered):
        return
    profile=self.profile.snapshot()
    if profile.get('equipment','companion')!='companion' or not (wearable(gear) or self.gear_asked):
        self.gear_considered=stamp  # the player's call, or nothing to choose from
        self.gear_asked=None
        return
    if (self.pending or self.unanswered or self.state['mode']=='off' or not self.state['context'].get('actions_allowed') or
        not self.state['context'].get('connected',True) or now-self.last_gear_try<20):
        return  # busy, or not theirs to act, or their body is away for a moment
    self.last_gear_try=now
    if self.state['mode']=='player2' and profile['game_client_id'] and profile.get('sheet'):
        recent=[]
        try:
            recent=[e['text'] for e in reversed(self._memory().select(
                kinds=('fight','fell','arrival','opinion','noted'),limit=8))]
        except Exception:
            pass  # a memory fault does not stop them dressing
        client=self.client_factory(profile['game_client_id'])
        own=self.state['context'].get('own_sheet')
        asked=[]
        facts=self._arms_facts()
        if facts:
            gear=dict(gear,notes=arms.gear_notes(facts,own,gear))   # what each weapon is for, and their training for it
        way=disciplines.rule(profile.get('discipline'),self._own_alignment())
        if way:
            asked.append(way)
        if self.gear_asked:
            asked.append('Just now your partner said to you: "'+self.gear_asked+'"')
            self.gear_asked=None
            self.gear_look_asked=True
        def choose():
            found=self._noted_for(client,profile,GEAR_SITUATION)+asked
            if own:
                return client.choose_gear(profile,gear,recent,found,own=own)
            return client.choose_gear(profile,gear,recent,found)
        future=self.executor.submit(choose)
        self.pending=(future,self.epoch,('gear',gear))
        self.last_think=now
        self._set(busy=True,error='',last_action='They are looking over what they carry.')
    else:
        self._take_gear(gear,None,'')


def _never_empty_handed(self,gear,now):
    """With nothing in their main hand and a weapon of theirs in the pack, it is taken up, without waiting for
        them to look over what they carry. Seen with Player2 answering on Haiku, 2026-11-15: its look did not come
        round in time, and it fought four waves bare-handed with a pistol in its pack. A rule of the game's facts,
        not a decision: which weapon is their discipline's, or the one their training goes with."""
    if (now<getattr(self,'armed_after',0) or not self.state['context'].get('connected')
            or not self.state['context'].get('actions_allowed') or not hasattr(self.bridge,'wear')):
        return
    facts=self._arms_facts()
    if not facts:
        return
    own,way=self.state['context'].get('own_sheet'),(self.profile.snapshot().get('discipline') or {}).get('arms')
    if 4 in worn(gear):
        # Their discipline dictates what is in their hand, while what they wear is theirs to choose: a weapon of
        # another kind is changed for one of theirs from the pack. Never when the player chooses for them.
        if self.profile.snapshot().get('equipment','companion')!='companion':
            return
        armed=arms.to_discipline(facts,own,gear,way)
    else:
        armed=arms.to_hand(facts,own,gear,way)
    if not armed:
        return
    self.armed_after=now+10
    if self.bridge.wear(armed[0],4):
        name=self.profile.snapshot()['name']
        had=worn(gear).get(4)
        self._set(gear=self.bridge.gear() or gear,last_action=name+' took up '+armed[1]+'.')
        self.gear_considered=self._gear_stamp(self.state.get('gear') or gear)
        try:
            self._memory().append('noted',name+' took up '+armed[1]+('; nothing was in their hand.' if not had else
                                  ' in place of '+had.get('name','what they held')+', which is not how they fight.'),how='saw',
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])


def _settled_gear(self,gear):
    """What they wear and carry once the game has caught up with a change. The host confirms the hand
        first and the bag a moment later; a view taken in between would look like something new and
        make them think the whole thing over again for nothing."""
    after=self.bridge.gear() or gear
    for _ in range(8):
        time.sleep(0.25)
        again=self.bridge.gear() or after
        if gear_stamp(again)==gear_stamp(after):
            return again
        after=again
    return after


def _gear_stamp(self,gear):
    """What they could wear and do wear, and what they are trained in: new training reopens the question
        of how they are armed, as a new item does."""
    # The sheet last read from the game: a moment without their body (a door, a scene) is not new training.
    own=self.state['context'].get('own_sheet') or getattr(self.bridge,'own_sheet',None) or self.own_seen
    self.own_seen=own
    return gear_stamp(gear),trained_in(own)


def _take_gear(self,gear,picked,note):
    # What they carry is read again before anything is put on: the look began seconds ago, and since then they
    # may have handed a thing over. Seen with Player2 answering, 2026-11-15: a pistol handed back was put on
    # again from the older view of the bag. A change for a thing no longer carried is dropped.
    now=self.bridge.gear() if hasattr(self.bridge,'gear') else None
    # Their picks are numbered by the list they were shown, so they are read against that list first.
    changes=legal_gear_changes(gear,picked) if isinstance(picked,dict) else plain_gear_changes(gear)
    if now:
        still={str(i.get('tpl') or '').lower() for i in now.get('bag') or []}
        changes=[c for c in changes if not c['tpl'] or str(c['tpl']).lower() in still]
        gear=now
    facts=self._arms_facts()
    way=(self.profile.snapshot().get('discipline') or {}).get('arms')
    if facts and way and self.profile.snapshot().get('equipment','companion')=='companion':
        # A weapon not of their discipline is not put in their hand while one of theirs is in the pack.
        kinds=arms.tables(facts)['kind']
        bag={str(i.get('tpl') or '').lower():i for i in (gear.get('bag') or [])}
        theirs=any(disciplines.fits(way,kinds.get(i.get('baseItem'))) and 4 in (i.get('slots') or []) for i in bag.values())
        if theirs:
            changes=[c for c in changes if not (c['slot']==4 and c['tpl'] and
                     not disciplines.fits(way,kinds.get((bag.get(str(c['tpl']).lower()) or {}).get('baseItem'))))]
    if facts and not any(c['slot']==4 and c['tpl'] for c in changes):
        armed=arms.to_hand(facts,self.state['context'].get('own_sheet'),gear,(self.profile.snapshot().get('discipline') or {}).get('arms'))
        if armed:
            changes=[c for c in changes if c['slot']!=4]+[dict(slot=4,tpl=armed[0],name=armed[1])]
            note+=' Nothing was in their hand, so they took up '+armed[1]+'.'
    done=[c for c in changes if self.bridge.wear(c['tpl'],c['slot'])]
    refused=[c['name'] for c in changes if c not in done]
    after=self._settled_gear(gear) if done else (self.bridge.gear() or gear)
    self._set(gear=after)
    # Their mind is made up about this arrangement; only something new reopens it.
    self.gear_considered=self._gear_stamp(after)
    why=picked.get('why','').strip() if isinstance(picked,dict) else ''
    if done:
        line=gear_line(done)
        try:
            name=self.profile.snapshot()['name']
            self._memory().append('noted',name+' changed what they wear. '+line+(' Their reason: "'+why+'"' if why else ''),
                                  how='said' if why else 'saw',module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
    else:
        line='They kept what they had on.'
    if refused:
        note+=' The host refused: '+', '.join(refused)+'.'
    self._set(error='',last_action=line+note)
    asked,self.gear_look_asked=self.gear_look_asked,False
    if asked and self.state['mode']=='player2':
        # Their partner spoke of it: what came of the look is told to them as what happened, and they say it
        # as it was (an answer given before the look may have promised what the game does not allow).
        told=looked_over(gear_line(done) if done else '',after,getattr(self,'handed_tpl',None))
        if told:
            self.attempt_line='You '+told
            self.attempt_of_list=False
    elif why and self.bridge.guest:
        self._say(why)


def _player_equips(self,payload):
    """The player dresses the companion from the panel (equipment set to "I decide")."""
    if self.profile.snapshot().get('equipment','companion')!='player':
        raise ValueError('They choose their own equipment. Set Equipment to "I decide" to choose for them.')
    gear=self.bridge.gear() if self.bridge.guest else None
    if not gear:
        raise ValueError('Their equipment cannot be read right now.')
    if not isinstance(payload,dict) or type(payload.get('slot')) is not int:
        raise ValueError('Choose an item and where it goes.')
    if payload.get('tpl') is None:
        number=0
    else:
        number=next((n for n,item in enumerate(wearable(gear),1) if item['tpl']==payload.get('tpl')),-1)
    changes=legal_gear_changes(gear,dict(changes=[dict(slot=payload['slot'],item=number)]))
    if not changes:
        raise ValueError('The game does not allow that item there.')
    done=[c for c in changes if self.bridge.wear(c['tpl'],c['slot'])]
    after=self.bridge.gear() or gear
    self.gear_considered=self._gear_stamp(after)
    self._set(gear=after,error='',last_action=('You chose for them: '+gear_line(done)) if done else
              'The host refused that change.')
    if done:
        try:
            name=self.profile.snapshot()['name']
            self._memory().append('noted','The player chose what '+name+' wears. '+gear_line(done),how='saw',
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])


def _player_levels(self,payload):
    """The player makes the companion's picks from the panel (level-ups set to "I decide")."""
    if self.profile.snapshot().get('level_ups','companion')!='player':
        raise ValueError('They choose their own level-ups. Set Level-ups to "I decide" to choose for them.')
    options=self.bridge.level_options() if self.bridge.guest else None
    if not options:
        raise ValueError('No level is waiting.')
    if payload is not None and not isinstance(payload,dict):
        raise ValueError('Those are not level-up choices.')
    picked=dict(payload,why='') if payload else None
    self._take_level(options,picked,' You chose these for them.' if payload else '')


def _create(self,choices):
    """Write the character sheet: resolve anything left to chance, then ask Player2 in the background."""
    if self.pending:
        raise ValueError('Wait for the current answer before creating a character.')
    choices=dict(choices or {})
    self.profile.choose_arms(choices.pop('arms',None))      # theirs to say once they exist, unless picked here
    past=past_companions(self.profile.path.parent)   # the last few written here: this one is to be unlike them
    seed=resolve_creation(choices,past=past)
    seed['avoid']=past
    profile=self.profile.snapshot()
    note=''
    if profile['actual_build']:
        # The body already exists in the game: its name, class and gender are fixed.
        seed.update(name=profile['name'],class_name=profile['build']['class_name'],gender=profile['build']['gender'])
        note=' They already exist in the game, so their name, class and gender were kept.'
    else:
        changes=dict(build=dict(profile['build'],class_name=seed['class_name'],gender=seed['gender']))
        if seed['name']:
            changes['name']=seed['name']
        self.profile.configure(changes)
    client=self.client_factory(profile['game_client_id'])
    future=self.executor.submit(client.create_sheet,seed)
    self.epoch+=1
    self.pending=(future,self.epoch,('create',seed,note))
    self.last_think=time.monotonic()
    self._set(busy=True,error='',last_action='Writing the character. This takes a few seconds.')


# Making the companion on the game's own screen

def _making_show(self,spec,rows,step):
    owner=self.bridge.player_in_play() if self.making is None else self.making['owner']
    if not owner:
        return False
    try:
        state=self.bridge.talk_open_with(owner,talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self._set(last_action='The screen for choosing your companion could not be opened ('+str(error)[:90]+').')
        self.making=None
        return False
    self.making=dict(step=step,picked=(self.making or {}).get('picked',{}),rows=rows,opened=state.get('opened'),owner=owner)
    return True


def _making_turn(self,now):
    """One look at the making of a companion on the game's screen: begin it when the game is in play and there
        is nobody yet, and carry each choice forward. Nothing here is asked of a model until the last choice is made."""
    if (not self.make_in_game or self.state['mode']!='player2' or self.bridge.guest or not self.bridge.host
            or not hasattr(self.bridge,'talk_open_with') or now-self.last_making<0.5):
        return
    self.last_making=now
    if self.making is None:
        if self.pending:
            return
        if self.profile.snapshot().get('sheet'):
            # They exist already: they walk in by themselves as soon as the game is in play.
            if now-self.last_arrival>=10 and self.bridge.player_in_play():
                self.last_arrival=now
                self.queue.put(('connect',None))
            return
        self._making_show(*talking.creation_exchange(0),0)
        return
    if self.making['step'] is None:
        # While their character sheet is being written in the background (8-18s), if the player clicked
        # "Wait for them." or dismissed the holding screen, show a reassuring HUD notice once.
        try:
            wstate=self.bridge.talk_state()
        except Exception:
            wstate={}
        if not wstate.get('running') and not self.making.get('told_wait'):
            self.making['told_wait']=True
            self._tell('Writing your companion — they will join you in a moment.')
        return   # they are being written: _finish_creation brings them in
    state=self.bridge.talk_state()
    if state.get('opened')!=self.making['opened']:
        self.making=None
        return
    done=talking.outcome(state,self.making['rows'])
    if not done:
        if not state.get('running'):
            self.making,self.make_in_game=None,False  # closed without choosing: not asked again unbidden
        return
    if done['kind']=='leave':
        self.making,self.make_in_game=None,False
        self._set(last_action='No companion was made. Ask again when you want one.')
        return
    picked=self.making['picked']
    following=None
    if done['kind']=='choose':
        picked[done['row']['key']]=done['row']['value']
        following=talking.creation_next(self.making['step'],picked)
    if following is not None:
        self._making_show(*talking.creation_exchange(following),following)
        return
    # Everything is chosen, or the rest is left to chance: they are written, and the screen holds until then.
    try:
        self._create(talking.creation_choices(picked))
    except ValueError as error:
        self._set(error=str(error))
        self.making=None
        return
    spec,rows=talking.creation_wait()
    self._making_show(spec,rows,None)


def _finish_creation(self,future,epoch,seed,note):
    if epoch!=self.epoch:
        self._set(last_action='Discarded a character written before the settings changed.')
        return
    made_in_game,self.making=self.making is not None,None
    if made_in_game and hasattr(self.bridge,'talk_close'):
        self.bridge.talk_close()           # the screen is let go whether or not they could be written
    sheet=future.result()
    # A first meeting belongs to the existing journey. Rotating an empty
    # record would orphan every save the player made before meeting them.
    if not note and self.profile.snapshot().get('sheet'):
        self._retire_memory()
        self._archive_timeline()
        self.body_seen = None
    profile=self.profile.set_sheet(sheet,sensitive=self.life_roll,rng=self.jedi_rng)
    if not note:
        self._sync_host_journey_mark(only_if_marked=True)
    remember_past(self.profile.path.parent,profile['sheet'],seed.get('sparks'))   # so the next one is made unlike them
    self.life_first=None  # a new person: nothing has been asked of their life
    self.task=None        # and they have no job in hand
    self._plan_drop()
    chosen=seed.get('temperament')
    if chosen:
        # The player's pick at creation. It is theirs from the start, so they are never asked which they are.
        self.profile.set_nature(dict(temperament=chosen,why=''))
        note=' Their temperament is the one you chose: '+chosen.replace('_','-')+'.'+note
    self.epoch+=1
    self._set(error='',last_action=profile['name']+' has been written: a '+seed['gender']+' '+seed['class_name']+
              ' from '+profile['sheet']['identity']['homeworld']+'.'+note)
    if made_in_game:
        self._tell(f"{profile['name']} ({seed['class_name'].title()} from {profile['sheet']['identity']['homeworld']}) is joining you.")
        self.last_arrival=float('-inf')    # and they walk in (_making_turn)
