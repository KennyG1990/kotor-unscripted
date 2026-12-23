"""Companion conversation. Methods share the active Controller instance."""
from concurrent.futures import CancelledError
import json
import time
from . import bench
from . import bouts
from . import conviction
from . import force_bond
from . import jedi
from . import retire
from . import trade
from . import voice as voices
from . import focus
from .persona import others_with_them, pressing
from .player2 import EMBED_MODEL, Player2Error
from .profile import ANSWERS_DEFAULT, DEBT_TELLS, FORCED_MIND_STEP, debt, depth_of, glad, lingering
from .reader import plan_from_reading, telling_words
from . import talk as talking
from .recall import plan_from_words, remember_for, search
from .record import planet_of
from .companion_rules import (
    HELD_WAIT, TALK_CLICK_KEPT, _HELD_BESIDE_RE,
)


def _think(self,client,profile,message,context,talk=None):
    """Off the game loop: gather what bears on the message from memory, then ask for the reply."""
    def check_active():
        if self.stop_event.is_set():
            raise CancelledError()

    check_active()
    memory=None
    # Which rules bear on the line, by meaning (focus.py): only those, and the ones the game's facts call for. A
    # stage direction ("[A fight has just ended.]") is routed by its own words too: unrouted, it carried every rule
    # (seen 2026-11-23 in the prompt trace: 6 of 10 replies, their rules about 11,500 characters each).
    meaning=focus.by_meaning(message.strip('[] '),getattr(client,'embed',None))
    check_active()
    if meaning is not None:
        context=dict(context,_focus=sorted(meaning))
        self.last_focus=sorted(meaning)
    self.life_recalled=None
    if self.state.get('gear'):
        context=dict(context,own_gear=self.state['gear'])  # what they have on and carry, beside what they can do
    try:
        record=self._memory()
        if not message.startswith('['):
            since=self._since_they_spoke(record,context)
            if since:
                context=dict(context,_since=since)
        if (profile.get('force_bond') or {}).get('status')=='active' and int((profile.get('force_bond') or {}).get('tier') or 0)>=3:
            fell_rows=record.select(kinds=('fell',),limit=2)
            if fell_rows:
                context=dict(context,_bond_losses=[e['text'] for e in fell_rows])
        mode=profile.get('long_memory','full')
        now=record.last_played or 0
        held=None
        if talk and talk.get('pick'):
            # A line chosen from the options needs no reading: what it attempts is already known, and the
            # game has ruled on it. It is searched for by its own meaning and its rare words.
            reading,plan=None,dict(queries=[message],terms=telling_words(record,[message]),unknown=[])
        else:
            check_active()
            held=self._held_beside(client,profile,message,record,now)
            early=self._answer_early(client,profile,message,context,talk,record,now)
            reading,plan,answer=self._read_and_answer(client,profile,message,context,talk,record,now)
            check_active()
            if self._missed_claim(reading,held):
                # Read as no claim, yet it goes against what they know: it is one, answered the careful way.
                reading,answer,early=dict(reading,claim=True),None,None
                plan=plan_from_reading(record,reading,message,now)
            if reading and reading.get('_slim') and answer is None:
                if reading.get('claim') and reading.get('clear')!='vague':
                    # Claim gate hit: skip slow read_line(), run keyword/semantic search + hold_against in decide().
                    plan=plan_from_words(record,message,now)
                    plan['skip']=False
                elif reading.get('needs_memory') or reading.get('clear')=='vague':
                    # Memory or vague gate hit: escalate to full read_line() for stranger/place/search precision.
                    full_reading,full_plan=self._read(client,profile,message,record,now)
                    if full_reading is not None:
                        reading,plan=full_reading,full_plan
                    else:
                        plan=plan_from_words(record,message,now)
                        plan['skip']=False
            if reading:
                self.attempt_read=(message,reading.get('attempt'),reading.get('claim') is True)
                self.ask_read=(message,reading.get('attempt'),reading.get('ask') or 'none')
            if answer is not None and plan.get('skip') and reading['clear']!='vague' and not plan.get('strangers'):
                # One call read the line and answered it: it was clear and nothing remembered bears on it.
                self.asked_meaning=False
                self.last_recalled=0
                self.memory_executor.submit(self._log_reading,message,reading,plan,[],mode+', read and answered in one call',now)
                return answer
            if early is not None and reading and plan.get('skip') and reading['clear']!='vague' and not plan.get('strangers'):
                # The line was understood and nothing remembered bears on it: the answer begun while it was
                # being read stands. The wait was the longer of the two calls, not their sum.
                try:
                    answer=early.result(timeout=90)
                    self.asked_meaning=False
                    self.last_recalled=0
                    self.memory_executor.submit(self._log_reading,message,reading,plan,[],mode+', answered while reading',now)
                    return answer
                except Exception:
                    pass  # the early answer failed: answer the careful way below
        check_active()
        if record.count() or reading or talk:
            try:
                memory=remember_for(record,message,now,mode=mode,embed=client.embed if mode=='full' else None,
                                    model=EMBED_MODEL,index=self.vector_index,plan=plan)
            except (Player2Error,AttributeError):
                # Meaning search needs Player2; words alone still work without it.
                memory=remember_for(record,message,now,mode='keyword' if mode=='full' else mode,plan=plan)
        if reading:
            memory['reading']=reading
            settled=self._held_settled(reading,held,memory.get('recalled'))
            if settled:
                memory['held']=settled   # already decided with all it needed: the reply does not ask again
            # Unclear: they ask, once. A second unclear line in a row is taken as it was read.
            memory['ask_first']=reading['clear']=='vague' and not self.asked_meaning
            self.asked_meaning=reading['clear']=='vague'
            self.memory_executor.submit(self._log_reading,message,reading,plan,memory['ids'],mode,now)
    except Exception as error:
        check_active()
        self._set(memory='Memory was unavailable for this reply: '+str(error)[:160])
        memory=None
    check_active()
    if memory is None:
        return client.decide(profile,message,context,talk=True) if talk else client.decide(profile,message,context)
    self._add_known(memory,record,context,(memory.get('reading') or {}).get('people') or [],now)
    self.last_recalled=len(memory['recalled'])
    try:
        # The chapters of their own life that came back to them for this line (for the journal, afterwards).
        came=[(entry.get('source') or {}).get('chapter') for entry in record.select(kinds=('life',),ids=memory['ids'])] if memory.get('ids') else []
        self.life_recalled=(message,[key for key in came if key])
    except Exception:
        self.life_recalled=None
    check_active()
    if talk:
        if talk.get('note'):
            memory['talk']=talk['note']
        return client.decide(profile,message,context,memory=memory,talk=True)
    return client.decide(profile,message,context,memory=memory)


@staticmethod
def _needs_held_beside(message):
    """Run speculative hold_against beside reading only for narrator-note/bracket spoofs or passed-exchange cues."""
    return bool(isinstance(message, str) and message and not message.startswith('[') and _HELD_BESIDE_RE.search(message))


def _held_beside(self,client,profile,message,record=None,now=0):
    """The short verdict on a typed line (persona.held_messages), begun at the same time as its reading, with what
        just happened (read from the record, as the reply is shown it) and nothing searched from memory yet: a future,
        or None."""
    if not self._needs_held_beside(message) or not hasattr(client,'hold_against'):
        return None
    try:
        happened=remember_for(record,message,now,mode='off')['recent'] if record is not None else []
    except Exception:
        happened=[]
    try:
        return self.held_executor.submit(client.hold_against,profile,message,dict(recent=happened,recalled=[]),
                                         partner=(self.state['context'].get('leader') or {}).get('name') or '')
    except RuntimeError:
        return None   # shutting down


def _held_settled(self,reading,held,recalled=None):
    """The verdict begun beside the reading, when the line is a claim and that verdict had all it needed: the
        game's record settled it (a thing or credits between the two of them), or nothing was recalled for the line
        either, so it was asked with the very same things. It then stands and is not asked for again. Otherwise None."""
    if held is None or not reading or not reading.get('claim') or reading.get('in_play'):
        return None
    if not held.done() and recalled:
        return None   # memory may change it: the reply asks with what was recalled
    try:
        verdict=held.result(timeout=0 if held.done() else HELD_WAIT)
    except Exception:
        return None
    if not verdict:
        return None
    return verdict if (len(verdict)>2 and verdict[2]) or not recalled else None


def _missed_claim(self,reading,held):
    """Whether the reading took the line for no claim while the verdict begun beside it found it goes against
        what they know. A verdict not back in time, or that failed, changes nothing."""
    if held is None or not reading or reading.get('claim') or reading.get('in_play') or reading.get('attempt')=='offer':
        return False
    try:
        verdict=held.result(timeout=HELD_WAIT)
    except Exception:
        return False
    return bool(verdict) and verdict[0]=='goes_against'


def _answer_early(self,client,profile,message,context,talk,record,now):
    """Begin the answer at once, with what just happened and nothing recalled, while the line is being read.
        It is used only if the reading then says no memory was needed and the line was clear; otherwise it is
        thrown away and the answer is made the careful way. Returns the pending answer, or None when this
        does not apply: the player set replies to careful, the line is not theirs, something has just
        happened in the conversation that the answer must be told of, or this client cannot read."""
    if (profile.get('answers',ANSWERS_DEFAULT)!='quick' or profile.get('reads_you','reader')!='reader' or message.startswith('[')
            or (talk and talk.get('note')) or not hasattr(client,'read_line')):
        return None
    try:
        first=remember_for(record,message,now,mode='off')
        self._add_known(first,record,context,[],now)
        other=self.client_factory(profile['game_client_id'])
        if talk:
            return self.early_executor.submit(other.decide,profile,message,context,memory=first,talk=True)
        return self.early_executor.submit(other.decide,profile,message,context,memory=first)
    except Exception:
        return None


def _read_and_answer(self,client,profile,message,context,talk,record,now):
    """The reading of the player's line, the search plan made from it, and, when Replies is set to one call
        and the line was clear with nothing remembered bearing on it, the answer given in that same call.
        Returns (reading, plan, answer or None). Without that setting, for a line that is not the player's own,
        when something has just happened in the conversation, or if the one call fails, the line is read the
        usual way and answer is None."""
    if (profile.get('answers',ANSWERS_DEFAULT)!='together' or profile.get('reads_you','reader')!='reader' or message.startswith('[')
            or (talk and talk.get('note')) or not hasattr(client,'read_and_answer')):
        return (*self._read(client,profile,message,record,now),None)
    spot=getattr(self.bridge,'last_place',None) or {}
    place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or '')) if x)
    began=time.monotonic()
    try:
        first=dict(remember_for(record,message,now,mode='off',recent_events=4),unsearched=True)
        self._add_known(first,record,context,[],now)
        if self.stop_event.is_set():
            raise CancelledError()
        reading,answer=client.read_and_answer(profile,message,context,memory=first,talk=bool(talk),place=place,
                                              hours=now/3600.0,places=record.planets_visited())
        plan=plan_from_reading(record,reading,message,now)
    except Exception:
        if self.stop_event.is_set():
            raise CancelledError()
        # The one call could not be made or read: the line is read by itself, as before.
        return (*self._read(client,profile,message,record,now),None)
    self.last_read_seconds=round(time.monotonic()-began,2)
    self._set(reading='Read as: '+reading['reading']+(' They could not tell what you meant.' if reading['clear']=='vague' else ''))
    return reading,plan,answer


def _read(self,client,profile,message,record,now):
    """The reader: Player2 says what the player is doing with the line, and that reading plans the memory
        search. Returns (reading, plan), or (None, None) when the word rules are to be used: the switch is on
        "words", the line is not the player's own, or the reading failed."""
    if profile.get('reads_you','reader')!='reader' or message.startswith('['):
        return None,None
    turns=[(profile['name'] if m.get('role')=='assistant' else 'Partner',m.get('content','')[:300])
           for m in profile['history'][-6:] if not m.get('content','').startswith('[')][-4:]
    spot=getattr(self.bridge,'last_place',None) or {}
    place=' on '.join(x for x in (spot.get('areaName') or '',planet_of(spot.get('module') or '')) if x)
    began=time.monotonic()
    try:
        if self.stop_event.is_set():
            raise CancelledError()
        reading=client.read_line(profile['name'],message,recent=turns,place=place,hours=now/3600.0,
                                 places=record.planets_visited())
        plan=plan_from_reading(record,reading,message,now)
        self.last_read_seconds=round(time.monotonic()-began,2)
    except Player2Error as error:
        self.last_read_seconds=round(time.monotonic()-began,2)
        self.asked_meaning=False
        self._set(reading='Player2 could not read the line first ('+str(error)[:90]+'), so the word rules were used.')
        self.memory_executor.submit(self._log_reading,message,None,None,[],'failed: '+str(error)[:120],now)
        return None,None
    except AttributeError:
        return None,None  # a client that cannot read: the word rules are used
    self._set(reading='Read as: '+reading['reading']+(' They could not tell what you meant.' if reading['clear']=='vague' else ''))
    return reading,plan


def _log_reading(self,message,reading,plan,reader_ids,mode,now):
    """One line per thing the player said, in a private file beside the profile: the reader's reading and
        what each planner would search for. This is the test set that comes from real play. It holds the
        player's own words, so it stays on this PC and is never committed."""
    try:
        record=self._memory()
        words=plan_from_words(record,message,now)
        by_words=[e['id'] for e in search(record,words,now)['entries']]  # exact words only: no extra Player2 call
        keep=lambda p: None if p is None else {k:p.get(k) for k in ('planet','played_from','played_to','timed','unknown',
                                                                    'abstain','skip','terms','queries')}
        entry=dict(at=time.strftime('%Y-%m-%dT%H:%M:%S'),played=now,line=message,memory_mode=mode,reading=reading,
                   read_seconds=getattr(self,'last_read_seconds',None),
                   reader_plan=keep(plan),reader_recalled=list(reader_ids),words_plan=keep(words),words_recalled=by_words)
        path=self.profile.path.with_name(self.profile.path.stem+'.reader-log.jsonl')
        with path.open('a',encoding='utf-8') as handle:
            handle.write(json.dumps(entry,ensure_ascii=False)+'\n')
    except Exception:
        pass  # the log is for study; it never stops a reply


@staticmethod
def _clamp_inner(before,inner,*,read=None,claimed=False):
    if not isinstance(inner,dict):
        return inner
    mood=(before.get('inner'),before.get('nature'),before.get('played'))
    still=lingering(*mood)
    happy=glad(*mood) if not still else None
    if (still and (inner.get('landed') in ('stung','uneasy') or inner.get('trust')=='less')
            and inner.get('believed')!='no'              # a lie they catch is a new thing, and is counted
            and depth_of(inner)<=still['depth']          # the old hurt speaking cannot go deeper than the old hurt did
            and read!='pressure'):
        # They were already sore when this line reached them, and the line was not read as an attack. The sting
        # they report, and any trust they say it cost, is the old hurt speaking: it is kept as carried, it costs
        # the player nothing more, and it does not start the hurt over again.
        return dict(inner,carried=True,**(dict(landed='unmoved') if inner.get('landed') in ('stung','uneasy') else {}),
                    **(dict(trust='same') if inner.get('trust')=='less' else {}))
    if (happy and (inner.get('landed') in ('warmed','pleased') or inner.get('trust')=='more')
            and not inner.get('owns_up')                 # owning up to a lie is a new thing, and is counted
            and depth_of(inner)<=happy['depth']          # the good mood speaking cannot go deeper than what began it
            and read not in ('social','offer')):         # thanks, a joke, a gift, a promise: a kindness of its own
        # They were already in a good mood when this line reached them, and the line was not read as a kindness.
        # The pleasure they report, and any trust they say it earned, is the mood speaking: it is kept as carried,
        # it earns the player nothing, and it does not start the good mood over again.
        return dict(inner,carried=True,**(dict(landed='unmoved') if inner.get('landed') in ('warmed','pleased') else {}),
                    **(dict(trust='same') if inner.get('trust')=='more' else {}))
    if (not still and read in ('ask','social') and not claimed
            and inner.get('landed')=='uneasy' and depth_of(inner)<=1 and inner.get('believed')!='no'):
        return dict(inner,landed='unmoved',depth=0)
    return inner


def _post_turn_client(self,profile):
    if self.state.get('mode')!='player2' or not profile.get('game_client_id'):
        return None
    try:
        client=self.client_factory(profile['game_client_id'])
    except Exception:
        return None
    return client if hasattr(client,'post_turn') else None


def _schedule_post_turn(self,client,before,message,reply,intent,at_played):
    recent=list((before.get('history') or ())[-4:])
    try:
        future=self.life_executor.submit(client.post_turn,before,message,reply,recent=recent)
    except RuntimeError:
        return
    self.post_turns.append((future,self.epoch,before.get('name'),before,message,reply,intent,at_played))


def _finish_post_turn(self):
    """Apply completed asynchronous post-turn classification (`attempt`, `ask`, `inner`, bond/debt/coercion/life)."""
    if not getattr(self,'post_turns',None):
        return
    waiting=[]
    for future,epoch,whose,before_snap,message,reply,intent,at_played in self.post_turns:
        if not future.done():
            waiting.append((future,epoch,whose,before_snap,message,reply,intent,at_played))
            continue
        try:
            post=future.result()
        except Exception:
            continue
        cur=self.profile.snapshot()
        if epoch!=self.epoch or self.state.get('mode')!='player2' or cur.get('name')!=whose or not isinstance(post,dict):
            continue
        attempt=post.get('attempt') or 'ask'
        ask=post.get('ask') or 'none'
        inner=self._clamp_inner(before_snap,post.get('inner'),read=attempt,claimed=False)
        if inner:
            self.profile.record_inner(message,inner,played=at_played)
        self.attempt_read=(message,attempt,False)
        self.ask_read=(message,attempt,ask)
        if self._note_yes(message,intent,reply):
            self._plan_drop()
            if self.task:
                self._task_end('they did only what was demanded')
        if inner:
            self._move_bond(inner,message,False,read=attempt)
        self._weigh_talk(message,inner)
        self._life_after(message,reply,attempt)
    self.post_turns=waiting


# Talking through the game's own conversation screen

def _show_exchange(self,reply,options,*,delivery='',inner=None,spoken=None):
    """Put the reply and the options on the host's conversation screen. False when the screen cannot be
        opened now (the reply then goes to the chat as it always has)."""
    try:
        stats=self.bridge.player_stats() or {}
        prof=self.profile.snapshot()
        owed=debt(prof.get('bond'))
        others=others_with_them(self.state['context'])
        options=talking.lean(options,owed['balance'],DEBT_TELLS,grudge=bool(self.profile.open_score()),
                             need=pressing(self.state['context'])['hurt']=='badly',
                             others=None if others is None else len(others))
        line_on_screen=talking.screen_line(reply)
        say_words=reply if spoken is None else spoken
        read_dur=voices.hold_seconds(say_words,talking.reading_seconds(line_on_screen),
                                     tts_active=self.voice.can_speak(prof))
        if getattr(self.bridge,'host',None) and hasattr(self.bridge,'host_items'):
            try:
                fresh_bag=self.bridge.host_items()
                if fresh_bag is not None:
                    self._set(host_items=fresh_bag)
                    self.last_bag=time.monotonic()
            except Exception:
                pass
        can_give=bool(self.state.get('host_items'))
        spec,rows=talking.exchange(line_on_screen,options,stats.get('tag',''),
                                   owed=owed['to_partner'][-2:] if owed['balance']>=DEBT_TELLS else (),
                                   give=can_give,journal=self._journal_row(),
                                   extra=self._talk_extra_rows(),stt=bool(prof.get('stt',False)),
                                   read_seconds=read_dur)
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+'); they answered in the chat.')
        return False
    self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
    self.talk_last=(reply,options)   # what "Back to talking" returns to
    shown_labels=[o.get('label','') for o in (options or ()) if isinstance(o,dict) and o.get('label')]
    prev_labels=list(getattr(self,'recent_talk_labels',()) or ())
    for lbl in shown_labels:
        if lbl not in prev_labels[-2:]:
            prev_labels.append(lbl)
    self.recent_talk_labels=prev_labels[-6:]
    self._speak_aloud(say_words,delivery=delivery,inner=inner)
    return True


def _journal_row(self):
    """For the conversation's journal row: None while they have written nothing, else whether an entry is new."""
    profile=self.profile.snapshot()
    if not profile.get('diary'):
        return None
    return profile.get('diary_count',0)>profile.get('diary_read',0)


def _talk_extra_rows(self):
    """Contextual conversation-screen rows (workbench, merchant, Jedi awakening, etc.)."""
    extra=[]
    ctx=self.state.get('context') or {}
    prof=self.profile.snapshot()
    place=getattr(self.bridge,'last_place',None) or {}
    extra.extend(jedi.extra_talk_rows(self))
    extra.extend(force_bond.extra_talk_rows(self))
    wb=bench.nearby_workbench(ctx)
    if wb:
        extra.append((dict(label=bench.BENCH_TALK_LABEL,line=bench.BENCH_TALK_SAID,end=True),
                      dict(kind='bench',target_id=wb['id'])))
    merchant=trade.nearby_merchant(ctx,getattr(self.bridge,'last_host_state',None))
    if merchant:
        extra.append((dict(label=trade.TRADE_TALK_LABEL,line=trade.TRADE_TALK_SAID,end=True),
                      dict(kind='shop',target_id=merchant['id'])))
    if retire.can_part_ways(prof,ctx,place):
        extra.append((dict(label=retire.PART_LABEL,line=retire.PART_SAID),dict(kind='retire_ask')))
    extra.extend(bouts.extra_talk_rows(self))
    return extra


def _show_turning(self):
    """Take the conversation screen the moment they are clicked, before their answer has come. Returns what
        the game calls that screen, or None when it could not be opened (their answer then opens it, as before)."""
    try:
        stats=self.bridge.player_stats() or {}
        spec,_=talking.turning_exchange(self.profile.snapshot()['name'],stats.get('tag',''))
        return self.bridge.talk_open(talking.encode(spec)).get('opened')
    except (ValueError,RuntimeError,AttributeError):
        return None


def _show_retire_confirm(self):
    """Show the confirmation step before parting ways in a safe hub."""
    try:
        stats=self.bridge.player_stats() or {}
        spec,rows=retire.confirm_exchange(self.profile.snapshot()['name'],stats.get('tag',''))
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The confirmation screen could not be opened ('+str(error)[:90]+').')
        return False
    self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
    return True


def _show_more_actions(self,row):
    """Open the overflow hub/camp actions sub-screen (`[More actions together]`)."""
    try:
        stats=self.bridge.player_stats() or {}
        spec,rows=talking.actions_exchange(
            self.profile.snapshot()['name'],
            row.get('utilities') or (),
            page=row.get('page',0),
            player_tag=stats.get('tag',''),
        )
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The actions screen could not be opened ('+str(error)[:90]+').')
        return False
    self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
    return True


def _show_give(self,page=0,said=''):
    """Put what the player carries on the conversation screen, to hand them something. False when the screen
        cannot be opened."""
    try:
        stats=self.bridge.player_stats() or {}
        items=self.bridge.host_items() or []
        self._set(host_items=items)
        spec,rows=talking.give_exchange(self.profile.snapshot()['name'],items,page,said,stats.get('tag',''))
        state=self.bridge.talk_open(talking.encode(spec))
    except (ValueError,RuntimeError,AttributeError) as error:
        self.talk=None
        self._set(last_action='The conversation screen could not be opened ('+str(error)[:90]+').')
        return False
    self.talk=dict(phase='choosing',rows=rows,opened=state.get('opened'))
    return True


def _talk_turn(self,context):
    """One look at the conversation on the game's screen: start it when the player turns to the companion,
        and carry their choice to the companion when they have made one."""
    if (self.talk or {}).get('legend_id'):
        return
    if self.state['mode']!='player2' or not self.bridge.guest or not hasattr(self.bridge,'talk_mark'):
        return
    seat_status=self.bridge.seat_talk_status() if hasattr(self.bridge,'seat_talk_status') else None
    if seat_status is not None:
        seat_cid,seat_talkable,seat_reqs=seat_status
        if self.talk_marked and (seat_talkable is False or (self.talk_client_id is not None and seat_cid!=self.talk_client_id)):
            self.talk_marked=False
        self.talk_client_id=seat_cid
        if seat_reqs<self.talk_seen:
            self.talk_seen=seat_reqs
    if not self.talk_marked:
        self.talk_marked=True
        if hasattr(self.bridge,'chat_time'):
            self.bridge.chat_time()  # what they say in the chat stays long enough to be read
        if not self.bridge.talk_mark(True):
            return
        self.talk_seen=self.bridge.talk_requests()
    if self.talk is None:
        asked=self.bridge.talk_requests()
        if asked<self.talk_seen:
            self.talk_seen=asked
        if asked>self.talk_seen:
            if self._in_fight(context):
                # Stray click on the companion during combat: never buffer or pop open a talk menu after the fight.
                self.talk_seen,self.talk_wanted=asked,None
            elif not self.pending and context.get('actions_allowed'):
                self.talk_seen,self.talk_wanted=asked,None
                self.jedi_convo_seq=int(getattr(self,'jedi_convo_seq',0) or 0)+1
                self.talk=dict(phase='answering',turned=self._show_turning())
                partner=(context.get('leader') or {}).get('name') or ''
                self._chat(talking.turn_to_talk(partner),talk=dict(note='',pick=False))
            else:
                # They were clicked while still answering something, or with a menu up. The click is not lost:
                # it is answered as soon as they are free, unless that takes so long it is no longer wanted.
                now=time.monotonic()
                if self.talk_wanted is None:
                    self.talk_wanted=now
                elif now-self.talk_wanted>TALK_CLICK_KEPT:
                    self.talk_seen,self.talk_wanted=asked,None
        return
    if self.talk['phase']=='typing' and not self.talk.get('box') and context.get('actions_allowed'):
        # They chose to say something of their own. The game's chat box is opened for them as soon as the
        # conversation screen has gone (the owner, 2026-11-13: "it didn't bring up a text box for me to type").
        self.talk['box']=True
        if hasattr(self.bridge,'open_chat'):
            self.bridge.open_chat()
    if self.talk['phase']=='answering' and self.talk.get('turned') is not None:
        # The screen that holds while they think. If the player left it, their answer goes to the chat.
        state=self.bridge.talk_state()
        if state.get('opened')==self.talk['turned'] and (not state.get('running') or state.get('node') in ('said','waiting')):
            self.talk=None
        return
    if self.talk['phase'] not in ('choosing','listening','transcribing'):
        return
    state=self.bridge.talk_state()
    if state.get('opened')!=self.talk['opened']:
        self._stop_voice()
        self.talk=None
        return
    done=talking.outcome(state,self.talk['rows'])
    if not done:
        if not state.get('running'):
            self._stop_voice()
            self.talk=None  # they closed it without choosing
        return
    game_id=self.profile.snapshot().get('game_client_id') or ''
    self.voice.stop_speaking(game_id)
    if self.talk['phase'] in ('listening','transcribing') and done['kind'] not in ('stt_send','stt_listen'):
        self.voice.cancel_listening(game_id)
    if done['kind']=='leave':
        self.talk=None
    elif done['kind']=='stt_listen':
        self._start_talk_stt()
    elif done['kind']=='stt_send':
        self._finish_talk_stt()
    elif done['kind']=='more_actions':
        self._show_more_actions(done['row'])
    elif done['kind']=='give':
        self._show_give(done['row'].get('page',0))
    elif done['kind']=='journal':
        self._show_journal(done['row'].get('page',0),opened=bool(done['row'].get('opened')))
    elif done['kind']=='hand':
        self._hand_on_screen(done['row'])
    elif done['kind']=='bench':
        self.talk=None
        try:
            self._set(last_action=self.bridge.open_bench(done['row']['target_id'],context,asked=bench.BENCH_TALK_SAID))
        except ValueError as error:
            self._set(last_action='Could not use the workbench: '+str(error)[:120])
    elif done['kind']=='shop':
        self.talk=None
        try:
            self._set(last_action=self.bridge.open_store(done['row']['target_id'],context,asked=trade.TRADE_TALK_SAID))
        except ValueError as error:
            self._set(last_action='Could not trade with the merchant: '+str(error)[:120])
    elif jedi.handle_talk_choice(self,done,context):
        pass
    elif force_bond.handle_talk_choice(self,done,context):
        pass
    elif bouts.handle_talk_choice(self,done,context):
        pass
    elif done['kind']=='jedi_lesson':
        self._start_jedi_lesson(context)
    elif done['kind']=='retire_ask':
        self._show_retire_confirm()
    elif done['kind']=='retire_confirm':
        self._start_part_ways(context)
    elif done['kind']=='back':
        last=getattr(self,'talk_last',None)
        if not (last and self._show_exchange(*last)):
            self._talk_over()
    elif done['kind']=='favour':
        if not self.pending:
            # Their partner calls in what they owe. What is asked next (within a few lines) is asked on it.
            self.talk=dict(phase='answering')
            self.favour_due=4
            self._chat(talking.CALL_IT_IN_SAID,talk=dict(note=talking.favour_note(done['row']['causes']),pick=True))
    elif done['kind']=='type':
        self.talk=dict(phase='typing')  # their next typed line is answered on the screen again
    elif not self.pending:
        option=done['option']
        self.talk=dict(phase='answering')
        if option['attempt']!='none':
            self._note_attempt(option,done['passed'],context)
        self._chat(option['line'],talk=dict(note=talking.attempt_note(option,done['passed']),pick=True))


def _talk_over(self):
    """End a conversation on the screen that is waiting for an answer that will not come."""
    self._stop_voice()
    if self.talk and self.talk.get('phase') in ('answering','listening','transcribing') and hasattr(self.bridge,'talk_close'):
        self.bridge.talk_close()
    self.talk=None


def _note_attempt(self,option,passed,context):
    """An attempt on the companion's will goes into their record, with how the game ruled on it."""
    name=self.profile.snapshot()['name']
    what=dict(persuade='tried to persuade '+name,lie='told '+name+' something untrue to get their way',
              force_persuade='used the Force on '+name+"'s mind")[option['attempt']]
    how=' It worked.' if passed else ' It did not work.'
    try:
        self._memory().append('noted','The player '+what+': "'+option['line']+'"'+how,how='saw',
                              module=context.get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    if option['attempt']=='force_persuade':
        # It worked, as the game has it. What it costs is theirs to keep: they know afterwards what was done.
        self.profile.move_bond('trust',-FORCED_MIND_STEP,'They bent your mind with the Force to get their way: "'+
                               ' '.join(option['line'].split())[:80]+'"')
        self.profile.hold_score('They bent your mind with the Force to get their way: "'+' '.join(option['line'].split())[:80]+'"')
    elif option['attempt']=='persuade' and passed:
        conviction.start(self,option['line'],context)
