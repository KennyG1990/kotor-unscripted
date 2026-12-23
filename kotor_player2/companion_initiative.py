"""Companion initiative. Methods share the active Controller instance."""
import time
from . import party_views
from . import diary as diaries
from .profile import LOW_TRUST
from . import talk as talking
from .companion_rules import (
    FIGHT_VIEW_SECONDS, FOUND_OUT_KINDS, FOUND_OUT_SECONDS, OPENED_ABOUT, OPENING_CHANCE,
    OPENING_COOLDOWN, OVERHEARD_SETTLE, SHIP_CHANCE, SHIP_KINDS, SHIP_MODULE, SHIP_SETTLE,
    SILENCE_SECONDS, TALK_DEED_HURT, TALK_DEED_LAUGHED, TALK_DEED_SCRIPT, TALK_DEED_SECONDS,
    TALK_DEED_SIDE, TALK_DEED_TRIGGER, UNPROMPTED_SECONDS, _claim_active_here,
)


def _first_look(self,context,now):
    """The first time they stand in the world, what is already in their record is marked as before their time:
        a fight already over is not theirs to judge, and what was said or where they had come to is no opening to
        speak. Done at once, whatever else they are busy with. (It used to wait until nothing was being thought
        over. Busy with their first questions of themselves, they then took the first fight after it for an old
        one and formed no view of it: found by the full run of checks, 2026-11-14.)"""
    if not context.get('connected') or (self.fight_seen is not None and self.heard_seen is not None):
        return
    try:
        record=self._memory()
        if self.fight_seen is None:
            latest=record.select(kinds=('fight',),limit=1)
            self.fight_seen=latest[0]['id'] if latest else 0
        if self.heard_seen is None:
            heard=record.select(kinds=('conversation',),limit=1)
            arrived=record.select(kinds=('arrival',),limit=1)
            newest=heard[0]['id'] if heard else 0
            self.heard_seen,self.arrival_seen=newest,(arrived[0]['id'] if arrived else 0)
            self.heard_latest,self.last_silence=(newest,now),now
    except Exception:
        return  # a memory fault does not stop them; it is tried again at the next look


def _maybe_judge_fight(self,context,now):
    """A fight has just ended and is in their record. Having been in it, they form their own view: how it
        went, how the player fought and whether they were looked out for. Only fights that end while they are
        here, and never more than one view a minute. A deed the game has counted is judged first."""
    if not context.get('connected') or self.pending or self.unanswered:
        return
    try:
        latest=self._memory().select(kinds=('fight',),limit=1)
    except Exception:
        return  # a memory fault does not stop them
    newest=latest[0]['id'] if latest else 0
    if self.fight_seen is None:
        self.fight_seen=newest  # fights from before they were here are not theirs to judge now
        return
    if newest==self.fight_seen:
        return
    since,self.fight_seen=self.fight_seen,newest
    self.profile.trust_by_fight()  # they came through it beside their partner
    self.profile.fought_beside()   # and it is one more thing they have seen of them
    self._goal_fights(context,since)
    name,told=self.profile.snapshot()['name'],latest[0]['text']
    fell=next((part for part in told.split('. ') if 'fell during it' in part),'')
    if name in fell and 'All of them went down' in told:
        self.profile.owe('to_partner',2,'You went down in a fight and they saw it through.')
    profile=self.profile.snapshot()
    if (now-self.last_fight_view<FIGHT_VIEW_SECONDS or self.state['mode']!='player2' or not profile['game_client_id']
            or not profile.get('sheet')):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'after_fight'):
        return
    partner=self._partner_name()
    # What led up to it begins after the fight before it (seen 2026-11-19 on gpt-oss-120b: a fight on Manaan where
    # nobody fell was asked with the one before on Tatooine where they went down, and they judged that one again:
    # "You left me behind", and their stand moved for it).
    led=self._memory().select(kinds=('conversation','fight','fell'),limit=6)
    before=next((e['id'] for e in led if e['kind']=='fight' and e['id']!=latest[0]['id']),None)
    happened=[e['text'] for e in reversed(led) if before is None or e['id']>before]
    # Whether they went down themselves is said, from the game's record of the fight. Seen 2026-11-22 in the
    # hidden-game explorer on gpt-oss-120b: after fights nobody fell in, "Explorer1 ran off while I lay broken".
    # Only from the witness's own list of who fell: a fight written without it says nothing either way.
    source=latest[0].get('source') or {}
    if isinstance(source.get('fell'),list):
        happened.append('You yourself '+('went down in it.' if name in source['fell'] else 'did not go down in it.'))
    self.last_fight_view=now
    self.pending=(self.executor.submit(self._evidenced,client.after_fight,profile,happened,happened,partner),self.epoch,
                  ('appraise',dict(kind='fight',shift=0,partner=partner,happened=[latest[0]['text']],
                                   module=context.get('module') or '',asked=happened)))
    self.last_think=now
    self._set(busy=True,error='',last_action='They are taking in the fight that just ended.')


def _opening(self,context,now):
    """What, if anything, gives them an opening to speak just now: (kind, what they are told of it), or None.
        Read from their own record: the player has finished talking with someone else, they have arrived
        somewhere, or nothing has been said between them for a long while. Each is an opening once."""
    record=self._memory()
    heard=record.select(kinds=('conversation',),limit=6)
    arrived=record.select(kinds=('arrival',),limit=1)
    newest_heard=heard[0]['id'] if heard else 0
    newest_arrival=arrived[0]['id'] if arrived else 0
    if self.heard_seen is None:
        # What was said and where they had come to before they were here is no opening now.
        self.heard_seen,self.arrival_seen,self.heard_latest,self.last_silence=newest_heard,newest_arrival,(newest_heard,now),now
        return None
    if newest_heard!=self.heard_latest[0]:
        self.heard_latest=(newest_heard,now)
    partner=self._partner_name()
    speaker_partner='Your partner' if partner=='your partner' else partner
    if newest_heard!=self.heard_seen and now-self.heard_latest[1]>=OVERHEARD_SETTLE:
        lines=[e['text'] for e in reversed(heard) if e['id']>self.heard_seen]
        self.heard_seen=newest_heard
        return 'overheard',(speaker_partner+' has just finished talking with someone else. You were standing there and heard it:\n'+
                            '\n'.join('- '+line for line in lines))
    if newest_arrival!=self.arrival_seen:
        self.arrival_seen=newest_arrival
        return 'arrival','You have just come somewhere new with '+partner+'. '+arrived[0]['text']
    if self.last_spoken is not None and now-max(self.last_spoken,self.last_silence)>=SILENCE_SECONDS:
        self.last_silence=now
        return 'silence','Neither of you has said anything for some minutes. You are walking on together.'
    return None


def _maybe_speak_first(self,context,now):
    """Something has given them an opening to speak without being asked. Whether it is taken up is a roll;
        what they say, and whether they say anything, is theirs. Never while they are answering, while the player
        is waiting on them, on the conversation screen, or soon after anything was last said between them."""
    if (self.state['mode']!='player2' or not context.get('connected') or not context.get('actions_allowed')
            or self.pending or self.unanswered or self.talk
            or self.step is not None or self.plan or getattr(self,'attempt_line',None)):
        return
    profile=self.profile.snapshot()
    if profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet') \
            or not profile.get('introduced'):
        return
    try:
        opening=self._opening(context,now)
    except Exception:
        return  # a memory fault does not stop them
    if self.last_spoken is None:
        self.last_spoken=now  # they have only just got here
    if (not opening or now-self.last_spoken<OPENING_COOLDOWN or not self._may_speak_unasked()
            or (profile.get('bond') or {}).get('trust',LOW_TRUST)<LOW_TRUST   # they have nothing to say to someone they do not trust
            or self.chance()>=OPENING_CHANCE[opening[0]]):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'speak_first'):
        return
    partner=(context.get('leader') or {}).get('name') or ''
    recent=[e['text'] for e in reversed(self._memory().select(
        kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
    self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[opening[1]]+list(recent),opening[1],recent,partner),self.epoch,
                  ('opening',dict(kind=opening[0],module=context.get('module') or '')))
    self.last_think=now
    self._set(busy=True,error='',last_action='Something is on their mind.')


def _maybe_find_out(self,context,now):
    """A lie found out later. When the game has shown them something new of the player (what they said to
        someone else, a fight, someone falling) and they hold things the player told them on trust, a small call
        sets the one against the other. If it shows one to be untrue, that costs trust as any caught lie does, goes
        into their record, and they may bring it up themselves."""
    if self.found_pending and self.found_pending[0].done():
        future,claims,name=self.found_pending
        self.found_pending=None
        try:
            found=future.result()
        except Exception:
            found=None  # not answered: nothing is found out
        profile=self.profile.snapshot()
        if found and profile['name']==name and self.profile.found_untrue(claims[found[0]]):
            claim,shows=claims[found[0]],found[1].rstrip('. ')
            partner=(context.get('leader') or {}).get('name') or 'their partner'
            cost=self.profile.lie_caught(claim)
            self.profile.move_bond('trust',-cost,'They told you "'+claim[:100]+'" and you have since seen otherwise'+
                                   (': '+shows if shows else '')+'.')
            try:
                self._memory().append('noted',name+' found out that '+partner+' had not told the truth, having said: "'+claim+
                                      '".'+(' What showed it: '+shows+'.' if shows else ''),how='concluded',
                                      module=context.get('module') or '',people=[partner] if partner!='their partner' else [])
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
            self._set(last_action='They have found out that something you told them was not true.')
            self.found_to_raise=dict(claim=claim,shows=shows,partner=partner)
    if (self.found_pending or self.state['mode']!='player2' or not context.get('connected') or self.pending
            or self.unanswered or now-self.last_found<FOUND_OUT_SECONDS):
        return
    try:
        seen=self._memory().select(kinds=FOUND_OUT_KINDS,limit=8)
    except Exception:
        return  # a memory fault does not stop them
    newest=seen[0]['id'] if seen else 0
    if self.found_seen is None:
        self.found_seen=newest  # what happened before they were here is not set against anything
        return
    if newest==self.found_seen:
        return
    cur_module=str(context.get('module') or '')
    raw_claims=[c for c in self.profile.taken_on_trust() if _claim_active_here(c,cur_module)]
    claims=[c['line'] for c in raw_claims]
    prompt_claims=[
        (f"[Said at {c.get('place') or 'an earlier place'}, which you have since left] {c['line']}"
         if c.get('module') and cur_module and c.get('module')!=cur_module else c['line'])
        for c in raw_claims
    ]
    fresh=[entry['text'] for entry in reversed(seen) if entry['id']>self.found_seen]
    self.found_seen=newest
    if not claims:
        return
    profile=self.profile.snapshot()
    client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
    if not hasattr(client,'found_out'):
        return
    self.last_found=now
    partner=(context.get('leader') or {}).get('name') or ''
    self.found_pending=(self.life_executor.submit(client.found_out,profile['name'],prompt_claims,fresh,partner),claims,profile['name'])


def _maybe_raise(self,context,now):
    """They have found out a lie. Whether they bring it up, and how, is theirs: it is put to them as an opening
        to speak, as soon as they are free. It is not held to the hourly rule: this has changed how they see the
        player. Someone who no longer trusts the player at all has nothing to say to them."""
    found=self.found_to_raise
    if (not found or self.state['mode']!='player2' or not context.get('connected') or not context.get('actions_allowed')
            or self.pending or self.unanswered or self.talk):
        return
    self.found_to_raise=None
    profile=self.profile.snapshot()
    if (profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet')
            or (profile.get('bond') or {}).get('trust',LOW_TRUST)<LOW_TRUST):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'speak_first'):
        return
    occasion=('You have just realised that something '+found['partner']+' told you was not true. They said: "'+found['claim']+
              '" You took them at their word then.'+(' What has shown you otherwise: '+found['shows']+'.' if found['shows'] else '')+
              ' It has cost them some of your trust. You may bring it up now, in your own manner, or keep it to yourself for the present.')
    recent=[e['text'] for e in reversed(self._memory().select(kinds=('arrival','fight','fell','party','conversation','opinion'),limit=6))]
    self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[occasion]+list(recent),occasion,recent,found['partner']),self.epoch,
                  ('opening',dict(kind='found_out',module=context.get('module') or '')))
    self.last_think=now
    self._set(busy=True,error='',last_action='Something you told them is on their mind.')


def _maybe_ship_talk(self,context,now):
    """A talk aboard (approved idea 5, company.py). With the other companion here, on the ship between worlds, and
        something behind them since the last talk, one of them may turn to the other about it. One talk a boarding,
        taken in turn; the player may listen or join. It is not held to the hourly rule, which is about starting to
        talk to the player."""
    if (self.company is None or self.state['mode']!='player2' or not context.get('connected')
            or not context.get('actions_allowed') or self.pending or self.unanswered or self.peer_waiting or self.talk):
        return
    aboard=(context.get('module') or '').lower()==SHIP_MODULE
    if self.ship_mark is not None and not aboard:
        return
    try:
        record=self._memory()
        arrived=record.select(kinds=('arrival',),limit=1)
        newest=record.select(limit=1)
    except Exception:
        return  # a memory fault does not stop them
    boarding=arrived[0]['id'] if arrived else 0
    if self.ship_mark is None:
        # What happened before they were here is not theirs to talk over, and a boarding they began on is no boarding.
        self.ship_mark,self.ship_boarding=(newest[0]['id'] if newest else 0),(boarding,None if aboard else now)
        return
    profile=self.profile.snapshot()
    own=profile['name']
    if (profile.get('speaks_first','sometimes')!='sometimes' or not profile['game_client_id'] or not profile.get('sheet')
            or not profile.get('introduced') or not self.company.others(own)):
        return
    if self.ship_boarding is None or self.ship_boarding[0]!=boarding:
        # A new boarding. Whether it is talked over is rolled once for it (None: this one lets it pass).
        self.ship_boarding=(boarding,now if self.chance()<SHIP_CHANCE else None)
    if self.ship_boarding[1] is None or now-self.ship_boarding[1]<SHIP_SETTLE:
        return
    if self.company.ship_talk_lately():
        # This boarding has had its talk, from one of them: what is behind them now has been talked over.
        self.ship_boarding=(boarding,None)
        self.ship_mark=max(self.ship_mark,newest[0]['id'] if newest else 0)
        return
    try:
        behind=[e for e in record.select(kinds=SHIP_KINDS,limit=10) if e['id']>self.ship_mark]
    except Exception:
        return
    behind=[e for e in behind if e['id']!=boarding]   # coming aboard is not itself something to talk over
    if not behind:
        self.ship_boarding=(boarding,None)
        return
    other=self.company.claim_ship_talk(own)
    if not other:
        return   # the other may open it, or this one will once the other has had the chance
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'speak_first'):
        self.company.release_ship_talk(own)
        return
    self.ship_asked=(boarding,self.ship_mark)   # given back if the call is turned away unanswered
    self.ship_boarding=(boarding,None)
    self.ship_mark=max(e['id'] for e in behind)
    partner=(context.get('leader') or {}).get('name') or ''
    happened=[e['text'] for e in reversed(behind)]
    occasion=('You have just come aboard the ship with '+(partner or 'your partner')+' and '+other+
              '. You may turn to '+other+' and talk over what you have been through, or let it pass.')
    self.pending=(self.executor.submit(self._evidenced,client.speak_first,profile,[occasion]+list(happened),occasion,happened,partner,to=other),self.epoch,
                  ('opening',dict(kind='ship',module=context.get('module') or '',to=other)))
    self.last_think=now
    self._set(busy=True,error='',last_action='Aboard, they are thinking over what they have been through with '+other+'.')


def _maybe_diary(self,context,now):
    """Their journal (approved idea 6, diary.py): when enough has happened since the last entry, they write the
        next one in their own time. It is their life between conversations, so it follows that choice of theirs."""
    if self.diary_pending and self.diary_pending[0].done():
        future,whose,upto,place,epoch=self.diary_pending
        self.diary_pending=None
        try:
            got=future.result()
            if epoch!=self.epoch or self.profile.snapshot()['name']!=whose:
                raise ValueError('the game stands elsewhere now')
            kept=self.profile.add_diary(got['title'],got['entry'],place,upto)
            self._set(last_action='They wrote in their journal: '+kept['title']+'.')
        except Exception as error:
            self._set(last_action='No journal entry was written: '+str(error)[:120])
        self.diary_last=now
    if self.diary_last is None:
        self.diary_last=now   # they have only just got here: time is counted from now
    if (self.diary_pending or self.state['mode']!='player2' or not context.get('connected')):
        return
    profile=self.profile.snapshot()
    if (not profile.get('background',True) or not profile['game_client_id'] or not profile.get('sheet')
            or not profile.get('introduced')):
        return
    try:
        record=self._memory()
        behind=[e for e in record.select(kinds=diaries.KINDS,limit=diaries.LOOKED_AT) if e['id']>profile.get('diary_mark',0)]
        arrived=record.select(kinds=('arrival',),limit=1)
    except Exception:
        return  # a memory fault does not stop them
    aboard=((context.get('module') or '').lower()==SHIP_MODULE and bool(arrived)
            and arrived[0]['id']>profile.get('diary_mark',0))
    if not behind or not diaries.due(len(behind),now-self.diary_last,aboard):
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'write_diary'):
        return
    partner=(context.get('leader') or {}).get('name') or ''
    others=list(self.company.others(profile['name'])) if self.company is not None else []
    last=(profile.get('diary') or [{}])[-1].get('entry','')
    said=diaries.said_lines(profile.get('history'),profile['name'],partner)
    happened=[e['text'] for e in reversed(behind)]
    self.diary_pending=(self.life_executor.submit(self._evidenced,client.write_diary,profile,happened,happened,said,partner,others,last),
                        profile['name'],max(e['id'] for e in behind),
                        (getattr(self.bridge,'last_place',None) or {}).get('areaName') or '',self.epoch)
    self.diary_last=now


def _maybe_party_view(self,context,now):
    """Earned impressions of canonical party members (party_views.py): after hearing them speak or fighting beside
        them, the companion forms a grounded view in the background and keeps it in their record."""
    pending=getattr(self,'party_view_pending',None)
    if pending and pending[0].done():
        future,whose,member,upto,module,epoch=pending
        self.party_view_pending=None
        try:
            view_text=future.result()
            if epoch!=self.epoch or self.profile.snapshot()['name']!=whose:
                raise ValueError('the game stands elsewhere now')
            self._memory().append('opinion',party_views.record_entry(whose,member,view_text),how='concluded',
                                  module=module,people=[member],source=dict(party_view=member,upto=upto))
            self._set(last_action='They formed an impression of '+member+'.',memory=self._memory_line())
            self.party_view_after=now+15
        except Exception as error:
            self._set(last_action='No impression of '+member+' was formed: '+str(error)[:120])
            self.party_view_after=now+party_views.RETRY_SECONDS
        return
    if (pending or now<getattr(self,'party_view_after',0.0) or self.state['mode']!='player2'
            or not context.get('connected') or self.pending or self.unanswered or self.talk):
        return
    profile=self.profile.snapshot()
    if (not profile.get('background',True) or not profile['game_client_id'] or not profile.get('sheet')
            or not profile.get('introduced')):
        return
    party_with_you=context.get('party_with_you') or []
    if not party_with_you:
        return
    exclude={profile['name'],(context.get('leader') or {}).get('name') or ''}
    exclude|=set(getattr(self.bridge,'seats_seen',None) or ())
    if self.company is not None:
        exclude|=set(self.company.others(profile['name']))
    try:
        record=self._memory()
        due=party_views.due_member(record,party_with_you,exclude=exclude,
                                   now_played=int(profile.get('played') or record.last_played or 0))
    except Exception:
        return
    if not due:
        self.party_view_after=now+15
        return
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'form_party_view'):
        return
    self.party_view_pending=(self.life_executor.submit(client.form_party_view,profile,due['member'],due['evidence'],
                                                       due['previous']),
                             profile['name'],due['member'],due['upto'],context.get('module') or '',self.epoch)
    self.party_view_after=now+party_views.RETRY_SECONDS


def _show_journal(self,page=0,opened=False):
    """Put an entry of their journal on the conversation screen. opened: from the row of the conversation, so the
        player has now read what is new, and they know it (the record says so; what they make of it is theirs).
        False when the screen cannot be opened."""
    try:
        stats=self.bridge.player_stats() or {}
        profile=self.profile.snapshot()
        spec,rows=talking.journal_exchange(profile['name'],profile.get('diary') or [],page,stats.get('tag',''))
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
        return False
    self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
    if opened and self.profile.read_diary():
        try:
            self._memory().append('noted',self._partner_name()+' read your journal, up to your newest entry.',how='saw',
                                  people=[self._partner_name()],module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
    return True


def _may_speak_unasked(self,view=None):
    """Whether they may begin talking now without being spoken to: once an hour at most, unless what has just
        happened (view: their own judgement of a deed or a fight) changed how they see the player substantially."""
    dramatic=bool(view) and ((view.get('matters') or 0)>=3 or view.get('shaken') in ('troubled','changed'))
    return dramatic or time.monotonic()-self.last_unprompted>=UNPROMPTED_SECONDS


def _take_opening(self,opening,line):
    """What they chose to say, unasked. It is said, and kept as said; silence is kept as nothing at all."""
    if not line:
        if opening['kind']=='ship' and self.company is not None:
            self.company.release_ship_talk(self.profile.snapshot()['name'])
        self._set(error='',last_action='They had an opening to speak and let it pass.')
        return
    if opening['kind']=='ship':
        # Said to the other companion, aboard: not a start of talk with the player, so the hourly rule is untouched.
        # The other hears it aloud (_hear_companions) and answers it (company.py).
        self.profile.record_turn('[Nobody had spoken to you. Aboard the ship you turned to '+opening['to']+
                                 ', who travels with you, about what you had been through.]',line,[])
        try:
            self._memory().append('said_self','"'+line+'" (to '+opening['to']+')',how='said',module=opening['module'],
                                  people=[opening['to']])
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])
        self._set(error='',last_action='Aboard, they turned to '+opening['to']+'.')
        if self.bridge.guest:
            self._say(line)
        return
    self.last_spoken=self.last_unprompted=time.monotonic()
    for pending_open in self.goal_to_say:
        if isinstance(pending_open,dict) and isinstance(pending_open.get('after'),(int,float)):
            pending_open['after']=max(pending_open['after'],self.last_spoken+180.0)
    about=OPENED_ABOUT.get(opening['kind'],'what was on your mind')
    self.profile.record_turn('[Nobody had spoken to you. You spoke first, about '+about+'.]',line,[])
    self._maybe_told(line)
    try:
        self._memory().append('said_self','"'+line+'"',how='said',module=opening['module'])
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self._set(error='',last_action='They spoke first.')
    if self.bridge.guest:
        self._say(line)


def _weigh_talk(self,line,inner):
    """After a reply: if the reader took the player's line as pressure or as an offer, it is weighed by a small
        call of its own, in the background. Nothing is asked for a line read as anything else."""
    read,self.attempt_read=self.attempt_read,None
    side=TALK_DEED_TRIGGER.get(read[1]) if read and read[0]==line else None
    if (not side or line.startswith('[') or self.deed_pending or not getattr(self.bridge,'count_deed',None)
            or time.monotonic()-self.last_talk_deed[side]<TALK_DEED_SECONDS):
        return
    profile=self.profile.snapshot()
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'weigh_line'):
        return
    partner=((self.state['context'].get('leader') or {}).get('name')) or 'Partner'
    before=[(profile['name'] if turn['role']=='assistant' else partner)+': '+turn['content'][:200]
            for turn in profile['history'][-6:-2] if not turn['content'].startswith('[')]
    self.deed_pending=(self.life_executor.submit(client.weigh_line,line,before),line,side,(inner or {}).get('landed'))


def _finish_weighing(self):
    """A weighed line: if it is a threat or a kindness of the side its reading allowed, and (for a threat)
        they did not laugh at it, the game's own script moves the player."""
    if not self.deed_pending or not self.deed_pending[0].done():
        return
    future,line,side,landed=self.deed_pending
    self.deed_pending=None
    try:
        weighs=future.result()
    except Exception:
        return  # not weighed: nothing is counted
    if TALK_DEED_SIDE.get(weighs)!=side or (side=='dark' and landed in TALK_DEED_LAUGHED):
        return
    if weighs=='jest' and landed not in TALK_DEED_HURT:
        return  # said lightly and it did not hurt them: a joke between them, whether or not they laughed
    if weighs in ('kindness','sacrifice'):
        try:  # what was done for them is owed, whether or not the game also counts it for the light
            self.profile.owe('to_partner',2 if weighs=='sacrifice' else 1,
                             ('They gave something up for you: "' if weighs=='sacrifice' else 'They did you a kindness: "')+
                             ' '.join(line.split())[:100]+'"')
        except ValueError as error:
            self._set(error=str(error))
    counted=self._count_talk_deed(line,weighs)
    if counted:
        self._set(last_action=counted.strip())


def _count_talk_deed(self,line,took):
    """What the player said to the companion counts for the player: the game's own script for such a choice is
        run on the host and the game moves the player. Returns what to tell the panel ('' when nothing was counted)."""
    script,deed=TALK_DEED_SCRIPT.get(took),TALK_DEED_SIDE.get(took)
    count=getattr(self.bridge,'count_deed',None)
    now=time.monotonic()
    if not script or not count or not self.bridge.guest or now-self.last_talk_deed[deed]<TALK_DEED_SECONDS:
        return ''
    if not count(script):
        return ''
    self.last_talk_deed[deed]=now
    self.own_shift_until=now+30
    name=self.profile.snapshot()['name']
    partner=((self.state['context'].get('leader') or {}).get('name')) or 'Their partner'
    try:
        self._memory().append('noted',partner+' said something to '+name+' that counted toward the '+deed+' side: "'+
                              ' '.join(line.split())[:160]+'"',how='heard',module=self.state['context'].get('module') or '',
                              people=[partner] if partner!='Their partner' else [])
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    return ' What you said to them counted toward the '+deed+' side.'
