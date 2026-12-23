"""Companion goals. Methods share the active Controller instance."""
import time
from .budget import OverBudget
from . import goal as goals
from . import quest as quests
from . import thread as threads
from .persona import others_with_them
from .profile import GOAL_SLOTS
from .record import planet_of
from .companion_rules import (
    ARRIVAL_SETTLE, GOAL_APART_MINUTES, GOAL_DUE_SECONDS, GOAL_OWED, GOAL_QUIET_MINUTES, GOAL_REGARD,
    GOAL_REST_MINUTES, GOAL_TRUST, QUEST_AGAIN_SECONDS, QUEST_DUE_SECONDS, QUEST_OWED, THREAD_TRUST,
)


# What they have set their heart on (goal.py): born from what happens in play, chosen and counted by code

def _goal_facts(self,context,profile,full=False):
    """What the game shows now that a want can be counted by, or filled in from. full: with the worlds their
        record has (asked of the record, so only when a want may be born)."""
    name=profile['name']
    level=self.witness.levels.get(name) if self.witness else None
    if type(level) is not int:
        level=(context.get('own_sheet') or {}).get('level')
    others=others_with_them(context)
    stand=(profile.get('alignment') or {}).get('value')
    been=[]
    if full:
        try:
            been=self._memory().planets_visited()
        except Exception:
            been=[]  # a memory fault does not stop them
    return dict(planet=planet_of(context.get('module')),been=been,
                homeworld=((profile.get('sheet') or {}).get('identity') or {}).get('homeworld') or '',
                others=len(others) if others is not None else None,level=level if type(level) is int else None,
                stand=stand if type(stand) is int else None,played=float(profile.get('played') or 0),
                partner=(context.get('leader') or {}).get('name') or '',own=name)


def _goal_event(self,event,context,now,**more):
    """Something has happened, by the game. The wants that are open may be counted by it; with room for one
        (two may be open at once, a short one and a long one), one may be born of it. event: 'look' (how things
        stand, each time they look), 'arrival', 'level', 'joined', 'fight', 'fell' (a fight one of the two went down
        in), 'deed' (the game counted something the player did), 'skill' (a skill of theirs worked), 'made' (they
        were made to do something), 'errands', 'refused' (they did not give way), 'time' (a long quiet stretch)."""
    profile=self.profile.snapshot()
    if not profile.get('sheet'):
        return
    counted='fight' if event in ('fight','fell') else event if event in ('deed','skill','refused') else 'look'
    facts=None
    for slot in GOAL_SLOTS:
        goal=profile.get(slot)
        if not goal or goal['done']:
            continue
        facts=facts or dict(self._goal_facts(context,profile),**more)
        moved=self.profile.goal_update(goals.advance(goal,counted,facts),slot)
        if moved and goals.met(moved[1]):
            self._goal_done(context,slot)
        elif moved and moved[1]['known'] and goals.worth_telling(*moved):
            self._tell(goals.progress_notice(profile['name'],moved[1]))   # only of a want the player has been told of
    self._quest_event(counted,context,now,more)
    if event!='look':
        self._thread_event(event,context,now,more)
    if event=='look' or self.goal_due or self.state['mode']!='player2' or not profile.get('introduced'):
        return
    profile=self.profile.snapshot()
    held=[profile.get(slot) for slot in GOAL_SLOTS if profile.get(slot)]
    wanted=[g for g in held if not g['done']]
    played=float(profile.get('played') or 0)
    if (len(wanted)>=len(GOAL_SLOTS) or any(played-g['ended']<GOAL_REST_MINUTES*60 for g in held if g['done'])
            or any(played-g['played']<GOAL_APART_MINUTES*60 for g in wanted)):
        return  # no room for another, or one is just behind them, or one has only just come to them
    facts=dict(self._goal_facts(context,profile,full=True),**more)
    chosen=goals.arise(self.goal_rng,event,facts,recent=profile.get('goal_log') or [],
                       had=[g['kind'] for g in (profile.get('goal_past') or [])+held],
                       open_now=[goals.horizon(g) for g in wanted])
    if chosen:
        self.goal_due=dict(chosen=chosen,born=goals.born_words(event,facts),facts=facts,until=now+GOAL_DUE_SECONDS)


def _maybe_goal(self,context,now):
    """Something gave rise to a want (code has chosen it). As soon as they are free they are asked once, as
        themselves, why it matters to them; unanswered within a little while, it passes."""
    due=self.goal_due
    if not due:
        return
    profile=self.profile.snapshot()
    wanted=[profile[slot] for slot in GOAL_SLOTS if profile.get(slot) and not profile[slot]['done']]
    if (now>due['until'] or not profile.get('sheet') or len(wanted)>=len(GOAL_SLOTS)
            or goals.horizon(due['chosen']) in [goals.horizon(g) for g in wanted]):
        self.goal_due=None
        return
    if (self.state['mode']!='player2' or not context.get('connected') or not profile['game_client_id'] or self.pending
            or self.unanswered or self.talk):
        return
    self.goal_due=None
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'state_goal'):
        return
    self.pending=(self.executor.submit(client.state_goal,profile,due['chosen'],due['born']),self.epoch,
                  ('goal',due['chosen'],due['born'],due['facts']))
    self.last_think=now
    self._set(busy=True,error='')


# The hidden answer of their life (thread.py): written once, kept from everyone, found out in pieces

def _maybe_thread(self,context,now):
    """Once they have introduced themselves, what really happened in the matter they most want to know is
        written, once, by an author's hand. They are not shown it."""
    profile=self.profile.snapshot()
    if (profile.get('thread') or not profile.get('sheet') or not profile.get('introduced') or self.state['mode']!='player2'
            or not context.get('connected') or not profile['game_client_id'] or self.pending or self.unanswered or self.talk
            or now-self.last_thread_try<120):
        return
    self.last_thread_try=now
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'write_thread'):
        return
    self.pending=(self.executor.submit(client.write_thread,profile),self.epoch,('thread',))
    self.last_think=now
    self._set(busy=True,error='')


def _thread_event(self,event,context,now,facts):
    """Something has happened, by the game, of a kind at which a piece of it can come to them. While they follow
        a quest of their own after the rest of it (quest.py), pieces come only from its leads."""
    profile=self.profile.snapshot()
    if (self.state['mode']!='player2' or not profile.get('sheet') or quests.is_open(profile.get('quest'))
            or not threads.may_release(self.thread_rng,profile.get('thread'),event,float(profile.get('played') or 0))):
        return
    seen=dict(self._goal_facts(context,profile),**(facts or {}))
    thread=self._thread_release(threads.how_words(event,seen),context,now,seen.get('partner') or '',
                                ARRIVAL_SETTLE if event=='arrival' else 0)
    if thread and not threads.done(thread) and self.quest_rng.random()<quests.CHANCE:   # a cold trail may be taken up again
        self._quest_offer(context,now)


def _thread_release(self,how,context,now,partner,settle=0):
    """The next piece is theirs from now on: it goes into their record, the player is told that they learned
        something (never what), and they are given the opening to speak of it. The last piece settles it. Returns
        the thread as it now stands, or None."""
    profile=self.profile.snapshot()
    thread=self.profile.thread_found(how)
    if not thread:
        return None
    name=profile['name']
    try:
        self._memory().append('noted',threads.learned_record(name,thread),how='concluded',module=context.get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    settled=threads.done(thread)
    self._tell(threads.settled_notice(name,thread) if settled else threads.learned_notice(name,thread))
    if settled:
        self.profile.move_bond('trust',THREAD_TRUST,threads.settled_cause(thread))
    self.goal_to_say.append(dict(occasion=threads.learned_occasion(thread,partner),kind='thread',partner=partner,
                                 after=max(now+settle,(getattr(self,'last_spoken',0) or 0)+60.0)))
    self._set(last_action='They have learned something about their own past.')
    return thread


# Their own quest (quest.py): the rest of the hidden answer, gone after on purpose, by leads the game can prove

def _quest_offer(self,context,now):
    """A piece has come and there is more to it: they have decided to go after the rest. The leads the game can
        give are gathered now, from their record and where they stand."""
    try:
        record=self._memory()
        arrivals=record.select(kinds=('arrival',),limit=60)
        been=record.planets_visited()
        beaten={}
        for entry in record.select(kinds=('fight',),limit=30):
            for name,count in ((entry['source'] if isinstance(entry['source'],dict) else {}).get('beaten') or {}).items():
                if type(count) is int:
                    beaten[name]=beaten.get(name,0)+count
    except Exception:
        return  # a memory fault does not stop them; the next piece may bring the thought again
    module=context.get('module') or ''
    offered=quests.offers(arrivals,planet_of(module),module,been,beaten,self.quest_rng)
    if offered:
        self.quest_due=(offered,now+QUEST_DUE_SECONDS)


def _maybe_quest(self,context,now):
    """The leads they chose, and what following it to the end changed in them, as each comes back; and the
        choosing itself, asked once they are free."""
    profile=self.profile.snapshot()
    if self.quest_pending and self.quest_pending[0].done():
        future,whose,epoch=self.quest_pending[:3]
        due=self.quest_pending[3] if len(self.quest_pending)>3 else None
        self.quest_pending=None
        try:
            got=future.result()
            thread=profile.get('thread')
            if epoch!=self.epoch or profile['name']!=whose or not thread or threads.done(thread):
                raise ValueError('it no longer stands as it did')
            quest=self.profile.set_quest(dict(got,about=thread['about']))
            if not quest:
                raise ValueError('they have one already')
            partner=self._partner_name()
            self._loyal_note(quests.begun_record(whose,quest),context)
            self._tell(quests.begun_notice(whose,quest))
            self.goal_to_say.append(dict(occasion=quests.begun_occasion(quest,partner),kind='quest',partner=partner,
                                         after=now))
        except Exception as error:
            if (isinstance(error,OverBudget) and error.minute and due and epoch==self.epoch and profile['name']==whose):
                self.quest_due=due   # only the minute's room turned it away: they choose once there is room (until it lapses)
                self.quest_again=now+QUEST_AGAIN_SECONDS
            self._set(last_action='They chose no lead to follow: '+str(error)[:120])
    if self.change_pending and self.change_pending[0].done():
        future,whose,epoch=self.change_pending[:3]
        self.change_pending=None
        try:
            changed=future.result()
            if epoch!=self.epoch or profile['name']!=whose:
                raise ValueError('the game stands elsewhere now')
            quest=self.profile.quest_update(changed=changed)
            self._loyal_note(quests.changed_record(whose,quest,changed),context)
            self._tell(quests.changed_notice(whose))
        except Exception as error:
            if isinstance(error,OverBudget) and error.minute and epoch==self.epoch and profile['name']==whose:
                self.change_again=now+QUEST_AGAIN_SECONDS   # only the minute's room turned it away: asked again shortly
            self._set(last_action='They said nothing of what it changed in them: '+str(error)[:120])
    again=getattr(self,'change_again',None)
    if again is not None and now>=again and not self.change_pending:
        self.change_again=None
        quest,thread=profile.get('quest'),profile.get('thread')
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
        if (quest and quest['done'] and not quest.get('changed') and thread and threads.done(thread) and client is not None
                and hasattr(client,'quest_change')):
            self.change_pending=(self.life_executor.submit(client.quest_change,profile,quest,thread,self._partner_name()),
                                 profile['name'],self.epoch)
    due=self.quest_due
    if not due or self.quest_pending or now<(getattr(self,'quest_again',None) or 0):
        return
    if now>due[1] or quests.is_open(profile.get('quest')) or threads.done(profile.get('thread')) or not profile.get('thread'):
        self.quest_due=None
        return
    if (self.state['mode']!='player2' or not context.get('connected') or not profile.get('background',True)
            or not profile['game_client_id'] or not profile.get('sheet') or not profile.get('introduced')):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'start_quest'):
        self.quest_due=None
        return
    self.quest_due=None
    self.quest_pending=(self.life_executor.submit(client.start_quest,profile,profile['thread'],due[0],self._partner_name()),
                        profile['name'],self.epoch,due)


def _quest_event(self,event,context,now,facts):
    """What the game has just shown, counted toward the leads of their quest. A lead done brings the next piece,
        found there; the last lead brings the rest of it. Settled, their partner is owed for it, and they are asked
        what it has changed in them. No lead done for a long stretch, and the trail goes cold."""
    profile=self.profile.snapshot()
    quest=profile.get('quest')
    if not quests.is_open(quest) or self.state['mode']!='player2':
        return
    name,partner=profile['name'],self._partner_name()
    if event=='look' and quests.lapsed(quest,float(profile.get('played') or 0)):
        quest=self.profile.quest_update(lapsed=True)
        self._loyal_note(quests.lapsed_record(name,quest),context)
        self._tell(quests.lapsed_notice(name,quest))
        return
    module=context.get('module') or ''
    moved=quests.advance(quest,event,dict(module=module,planet=planet_of(module),beaten=(facts or {}).get('beaten')))
    if not moved:
        return
    quest=self.profile.quest_update(moved)
    if not quest:
        return
    for _,lead in moved:
        if not lead['done']:
            continue
        last=all(l['done'] for l in quest['leads'])
        settle=ARRIVAL_SETTLE if lead['kind'] in ('place','world') else 0
        before=len(self.goal_to_say)
        thread=self._thread_release(quests.how_found(lead),context,now,partner,settle)
        while last and thread and not threads.done(thread):
            thread=self._thread_release(quests.how_found(lead),context,now,partner,settle)
        # The rest of it all at once is one discovery: they are given one opening, the last, which holds it all.
        fresh=self.goal_to_say[before:]
        self.goal_to_say[before:]=fresh[-1:]
        self._tell(quests.lead_notice(name,lead))
    thread=self.profile.snapshot().get('thread')
    if all(l['done'] for l in quest['leads']) or threads.done(thread):
        quest=self.profile.quest_update(done=True)
        self.profile.owe('to_partner',QUEST_OWED,quests.owed_cause(quest))
        client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
        if thread and threads.done(thread) and client is not None and hasattr(client,'quest_change') and not self.change_pending:
            self.change_pending=(self.life_executor.submit(client.quest_change,self.profile.snapshot(),quest,thread,partner),
                                 name,self.epoch)


def _goal_given(self,chosen,why,born='',facts=None):
    profile=self.profile.snapshot()
    given=self.profile.set_goal(goals.first_goal(chosen,why,profile.get('played') or 0,born,facts))
    if given:
        # The player is told only that something is on their mind, and learns what by talking to them (the
        # owner agreed, 2026-11-14). They are given the opening to say it themselves.
        self._tell(goals.mind_notice(profile['name']))
        partner=(self.state['context'].get('leader') or {}).get('name') or ''
        self.goal_to_say.append(dict(occasion=goals.want_occasion(given,partner),kind='want',partner=partner,after=max(time.monotonic(),(getattr(self,'last_spoken',0) or 0)+60.0)))
        self._set(error='',last_action='They have set their heart on something: '+goals.aim(given)+'.')


def _maybe_told(self,said):
    """They have just said something while their partner does not know what they have set their heart on: it is
        read, off to the side, whether that told them."""
    profile=self.profile.snapshot()
    slot=next((s for s in GOAL_SLOTS if profile.get(s) and not profile[s]['done'] and not profile[s]['known']),None)
    if (not said or not slot or self.told_pending or self.state['mode']!='player2' or not profile['game_client_id']):
        return
    goal=profile[slot]
    client=self.client_factory(profile['game_client_id'])
    if hasattr(client,'told_goal'):
        self.told_pending=(self.life_executor.submit(client.told_goal,profile['name'],goal,said),slot,goal['played'],goal['kind'])


def _told_done(self):
    """What that reading came back with. Told, the player is told what it is, and from then on how it goes."""
    if not self.told_pending or not self.told_pending[0].done():
        return
    future,slot,played,kind=self.told_pending
    self.told_pending=None
    try:
        told=future.result()
    except Exception:
        return  # not read: it is read again the next time they say something
    goal=self.profile.snapshot().get(slot)
    if told is True and goal and (goal['played'],goal['kind'])==(played,kind):
        known=self.profile.goal_known(slot)
        if known:
            self._tell(goals.given_notice(self.profile.snapshot()['name'],known))


def _goal_watch(self,context,now):
    """Each time they look: how things stand is counted toward an open want, and what has changed since the
        last look (a new world, a new level of theirs, someone joining, a long quiet stretch) may give rise to one."""
    if not context.get('connected'):
        return
    profile=self.profile.snapshot()
    if not profile.get('sheet'):
        return
    facts=self._goal_facts(context,profile)
    names=others_with_them(context) or []
    trust=(profile.get('bond') or {}).get('trust')
    seen,self.goal_seen=self.goal_seen,dict(planet=facts['planet'],level=facts['level'],names=names,trust=trust)
    if self.goal_quiet_from is None and profile.get('introduced'):
        self.goal_quiet_from=facts['played']
    self._goal_event('look',context,now,trust_fell=bool(seen) and type(trust) is int and type(seen['trust']) is int
                     and trust<seen['trust'])
    if not seen:
        return
    if facts['planet'] and facts['planet']!=seen['planet']:
        self._goal_event('arrival',context,now)
    if type(facts['level']) is int and type(seen['level']) is int and facts['level']>seen['level']:
        self._goal_event('level',context,now)
    new=[name for name in names if name not in seen['names']]
    if new:
        self._goal_event('joined',context,now,joined=new[0])
    held=[profile[slot] for slot in GOAL_SLOTS if profile.get(slot)]
    quiet_from=max([self.goal_quiet_from or 0]+[max(g['ended'],g['played']) for g in held])
    if (len([g for g in held if not g['done']])<len(GOAL_SLOTS) and self.goal_quiet_from is not None
            and now-self.last_goal_try>=120 and facts['played']-quiet_from>=GOAL_QUIET_MINUTES*60):
        self.last_goal_try=now
        self._goal_event('time',context,now)


def _goal_fights(self,context,since):
    """Fights that have ended since they last looked (since: the newest they had seen), each as the witness
        wrote it down, never as anyone tells it."""
    name=self.profile.snapshot()['name']
    partner=(context.get('leader') or {}).get('name') or ''
    try:
        fresh=[e for e in self._memory().select(kinds=('fight',),limit=6) if e['id']>since]
    except Exception:
        return  # a memory fault does not stop them
    for entry in reversed(fresh):
        source=entry['source'] if isinstance(entry['source'],dict) else {}
        fell=source.get('fell') or []
        self._goal_event('fell' if name in fell or (source.get('leader') or partner) in fell else 'fight',context,time.monotonic(),
                         source=source,text=entry['text'],beaten=source.get('beaten') or {},
                         partner=source.get('leader') or partner)


def _goal_done(self,context,slot='goal'):
    """It is met, once. Something moves between the two, with its cause; it goes into their record; the player
        is told; and they are given the opening to speak of it."""
    goal=self.profile.goal_done(slot)
    if not goal:
        return
    name=self.profile.snapshot()['name']
    partner=(context.get('leader') or {}).get('name') or ''
    moves=goals.MOVES[goal['kind']]
    if moves=='owe':
        self.profile.owe('to_partner',GOAL_OWED,goals.done_cause(goal))   # they were brought there, or given it
    else:
        self.profile.move_bond(moves,GOAL_TRUST if moves=='trust' else GOAL_REGARD,goals.done_cause(goal))
    try:
        self._memory().append('noted',goals.done_record(goal,name,partner or 'their partner'),how='saw',
                              module=context.get('module') or '',people=[partner] if partner else [])
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self._tell(goals.done_notice(name,goal))
    settled=time.monotonic()+(ARRIVAL_SETTLE if goal['kind'] in ('reach','home','worlds') else 0)
    self.notice_after=max(self.notice_after,settled)
    self.goal_to_say.append(dict(occasion=goals.done_occasion(goal,partner),kind='goal',partner=partner,after=settled))
    self._thread_event('met',context,time.monotonic(),{})
    self._set(last_action='What they had set their heart on is done: '+goals.aim(goal)+'.')


def _maybe_goal_said(self,context,now):
    """Their goal has just been met. Whether they speak of it, and how, is theirs: it is put to them as an
        opening as soon as they are free, and is not held to the hourly rule."""
    met=next((opening for opening in self.goal_to_say if now>=opening['after']),None)
    if (not met or self.state['mode']!='player2' or not context.get('connected')
            or not context.get('actions_allowed') or self.pending or self.unanswered or self.talk
            or self.step is not None or self.plan or getattr(self,'attempt_line',None)):
        return
    self.goal_to_say.remove(met)
    profile=self.profile.snapshot()
    if profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet'):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'speak_first'):
        return
    recent=[e['text'] for e in reversed(self._memory().select(kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
    self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[met['occasion']]+list(recent),met['occasion'],recent,met['partner']),self.epoch,
                  ('opening',dict(kind=met['kind'],module=context.get('module') or '')))
    self.last_think=now
    self._set(busy=True,error='',last_action='What they have set their heart on is on their mind.')
