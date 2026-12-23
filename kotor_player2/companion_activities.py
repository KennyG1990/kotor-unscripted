"""Companion activities. Methods share the active Controller instance."""
import time
from .budget import OverBudget
from . import bouts
from . import jedi
from . import duel as duels
from . import pazaak as pazaaks
from .player2 import Player2Error
from .companion_rules import (
    DUEL_LOOK, LESSON_AFTER,
)


# Duels (duel.py)

def _watch_duel(self,context,now):
    """A duel they started: the one drawn on is told, the game is asked how it stands, and once one of them has
        yielded (or it has gone on too long) it is ended, and both are given the opening to speak."""
    started=getattr(self.bridge,'last_duel',None)
    if started and not self.duel:
        self.bridge.last_duel=None
        self.duel=dict(started,mine=True,last_look=0.0)
        own=self.profile.snapshot()['name']
        other=self._duel_peer(started['b'],started.get('against'))
        if other is not None:
            other.duel_drawn_on(own,started)
        self._set(last_action='In a duel with '+started['against']+'.')
    duel=self.duel
    if not duel or not duel.get('mine') or now-duel['last_look']<DUEL_LOOK:
        return
    duel['last_look']=now
    try:
        standing=next((d for d in self.bridge.duel_status() if {d.get('a'),d.get('b')}=={duel['a'],duel['b']}),None)
    except (RuntimeError,OSError,ValueError):
        return
    a_side,b_side=(standing or {}).get('first') or {},(standing or {}).get('second') or {}
    low=min(duel['a'],duel['b'])
    own_side,their_side=(a_side,b_side) if duel['a']==low else (b_side,a_side)
    awaken_snap=False
    if duel.get('awaken_trial'):
        o_hp,o_max=own_side.get('hp'),own_side.get('max')
        t_hp,t_max=their_side.get('hp'),their_side.get('max')
        pushed=(type(o_hp) is int and type(o_max) is int and o_max>0 and o_hp<=max(1,int(o_max*0.65))) or (
                type(t_hp) is int and type(t_max) is int and t_max>0 and t_hp<=max(1,int(t_max*0.65)))
        awaken_snap=pushed or (now-duel['started']>=15)
    too_long=now-duel["started"]>duels.DUEL_SECONDS
    if standing and not (own_side.get('yielded') or their_side.get('yielded') or awaken_snap or too_long):
        bouts.watch_mid_bout(self,duel,own_side,their_side)
        return
    try:
        self.bridge.duel_end(duel['a'],duel['b'])
        if hasattr(self.bridge,'duel_restore'):
            self.bridge.duel_restore(duel)
    except (RuntimeError,OSError,ValueError):
        pass
    own=self.profile.snapshot()['name']
    yielded=own if own_side.get('yielded') else duel['against'] if their_side.get('yielded') else ''
    awoke=jedi.on_duel_awakening(self,duel)
    if awoke:
        self.duel=None
        self.bridge.duel_ended=time.monotonic()
        return
    wager_note=bouts.settle_bout(self,duel,own_name=own,other_name=duel['against'],yielded=yielded,drawn=not yielded)
    self.duel_over(own,duel['against'],yielded,drawn=not yielded,wager_note=wager_note)
    other=self._duel_peer(duel['b'],duel.get('against'))
    if other is not None:
        other.duel_over(other.profile.snapshot()['name'],own,yielded,drawn=not yielded)


# Gifts (idea 3)

def _watch_gift(self,context):
    """A thing they just gave: it goes into their record; given to the other companion, that one is told who
        gave it, keeps it in their record, thinks a little better of the giver, and has the opening to say so."""
    given=getattr(self.bridge,'last_gift',None)
    if not given:
        return
    self.bridge.last_gift=None
    own,thing=self.profile.snapshot()['name'],given.get('name') or self._carried_name(given['tpl'])
    self.gear_tick_seen=None
    self.last_bag=float('-inf')
    why=next((t['content'] for t in reversed(self.profile.snapshot()['history']) if t['role']=='assistant'),'')[:200]
    try:
        self._memory().append('noted',own+' gave '+thing+' to '+given['to']+'.',how='saw',people=[given['to']],
                              module=context.get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    if not given.get('peer'):
        self.profile.passed_over('to_partner',what=thing,how='gave')   # to their partner, not the other companion
    self._set(last_action=own+' gave '+thing+' to '+given['to']+'.')
    other=self._duel_peer(given.get('to_id'),given['to']) if given.get('peer') else None
    if other is not None:
        other.gift_received(own,thing,why)


def gift_received(self,giver,thing,why=''):
    """The other companion gave them something."""
    own=self.profile.snapshot()['name']
    try:
        self._memory().append('noted',giver+' gave '+own+' '+thing+'.',how='saw',people=[giver],
                              module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    self.profile.note_gift(giver)   # kept with what is between the two of them, not with their partner
    self.gear_tick_seen=None
    self.last_bag=float('-inf')
    self.peer_waiting.insert(0,'['+giver+' has just given you '+thing+(', saying: "'+why+'"' if why else '')+
                             '. It is in your pack now. Say what you say to '+giver+', by name.]')
    self._set(last_action=giver+' gave them '+thing+'.')


# Pazaak (pazaak.py)

def _watch_pazaak(self,context,now):
    """A game of pazaak they sat down to: on their turn they are asked their move (one small call), the game
        takes it if it is legal, and once it is over it goes into their record and they have the opening to speak."""
    started=getattr(self.bridge,'last_pazaak',None)
    if started and not self.pazaak:
        self.bridge.last_pazaak=None
        self.pazaak=dict(started,calls=0,pending=None,last_look=0.0,moves=0,refused=0,said=0)
        self._set(last_action='At the pazaak table with '+started['partner']+'.')
    game=self.pazaak
    if not game:
        return
    if game['pending'] is not None:
        if not game['pending'][0].done():
            return
        future,state=game['pending']
        game['pending']=None
        try:
            move=future.result()
            command=pazaaks.check_move(move,state)
        except OverBudget as error:
            if getattr(error,'minute',False):
                # Only the minute was full: the game plays this one turn (its own wait), they are asked again
                # on the next, and the refused call does not count against the game's calls.
                game['calls']=max(0,game['calls']-1)
                game['skipped']=game.get('skipped',0)+1
                self._set(last_action='The game played one pazaak turn for them: '+str(error)[:100])
            else:
                self._pazaak_hand_over(game,str(error))
            command=move=None
        except Player2Error as error:
            # Player2 could not answer (seen 2026-11-17: every call turned away upstream). Not a move the table
            # refused. The game plays this turn and they are asked again on the next: a request that got no answer
            # cost nothing, so they keep trying (the owner, 2026-11-17). Three answers in a row that could not be
            # used (each one cost joules) hand the rest of the match to the game.
            game['failed']=game.get('failed',0)+1
            if getattr(error,'answered',False):
                game['failed_row']=game.get('failed_row',0)+1
            self._set(last_action='Player2 could not be asked for their pazaak move; the game played this turn '
                                  'and they will be asked again: '+str(error)[:100])
            if game.get('failed_row',0)>=3:
                self._pazaak_hand_over(game,'Player2 gave three answers in a row that could not be used')
            command=move=None
        except Exception as error:
            game['refused']+=1
            self._set(last_action='Their pazaak move was not one the table allows: '+str(error)[:100])
            command=None
            move=None
        if move is not None:
            game['failed_row']=0
        if command:
            # The table as it stands now: a move chosen for a turn the game has since played for them (its own
            # wait ran out), or for a game that has ended, is dropped, never sent onto a different board.
            try:
                fresh=self.bridge.pazaak_state()
            except (RuntimeError,OSError,ValueError):
                fresh={}
            if not pazaaks.same_turn(state,fresh):
                game['stale']=game.get('stale',0)+1
                game.setdefault('stale_why',[]).append(dict(
                    why='ended' if not fresh.get('active') else 'turn over' if not fresh.get('companionTurn') else 'table changed',
                    fallbacks=(state.get('fallbacks'),fresh.get('fallbacks')),waited=(state.get('waited'),fresh.get('waited'))))
                self._set(last_action='Their pazaak move came after the game had played that turn for them.')
                command=None
        took=False
        if command:
            try:
                took=self.bridge.pazaak_move(command)
            except (RuntimeError,OSError,ValueError) as error:
                game['stale']=game.get('stale',0)+1
                self._set(last_action='The table did not take their pazaak move: '+str(error)[:100])
        if took:
            game['moves']+=1
            said=pazaaks.clean_say(move)
            if said:
                game['said']+=1
                try:
                    self._say(said)
                except (RuntimeError,OSError,ValueError,AttributeError):
                    pass
    if now-game['last_look']<pazaaks.PLAY_LOOK:
        return
    game['last_look']=now
    try:
        state=self.bridge.pazaak_state()
    except (RuntimeError,OSError,ValueError):
        return
    if not state.get('active'):
        last=state.get('last') or {}
        self.pazaak=None
        if last:
            self._pazaak_over(game,last)
        return
    if not state.get('companionTurn') or game.get('handed'):
        return
    profile=self.profile.snapshot()
    client=self.client_factory(profile['game_client_id']) if profile['game_client_id'] else None
    if game['calls']>=pazaaks.MOVE_CALLS or self.state['mode']!='player2' or client is None or not hasattr(client,'pazaak_move'):
        self._pazaak_hand_over(game,'no more calls for this game')
        return
    game['calls']+=1
    said='\n'.join(t['role'].replace('assistant','you').replace('user','them')+': '+t['content'] for t in profile['history'][-2:])
    game['pending']=(self.table_executor.submit(client.pazaak_move,profile,state,game['partner'],said),state)


def _pazaak_hand_over(self,game,why):
    """They cannot play on (out of calls for this game, or of joules): the game's own play takes their side for
        the rest of the match at once, rather than after its wait on each turn."""
    if game.get('handed'):
        return
    game['handed']=why
    try:
        self.bridge.pazaak_builtin()
    except (RuntimeError,OSError,ValueError,AttributeError):
        pass
    self._set(last_action='The game plays the rest of their pazaak match: '+why[:120])


def _pazaak_over(self,game,last):
    """A game of pazaak is over: it goes into their record, the games add up, and they have the opening to speak."""
    own=self.profile.snapshot()['name']
    partner=game['partner']
    happened=pazaaks.outcome_words(own,partner,last)
    try:
        self._memory().append('noted',happened,how='saw',people=[partner],module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    tally=self.profile.count_game(partner,last.get('result') in ('companion_won','player_forfeited'))
    moved=int(last.get('moved') or 0)
    if moved>0:
        self.profile.passed_over('to_them' if last.get('result') in ('companion_won','player_forfeited') else 'to_partner',
                                 credits=moved,how='pazaak')
    self.pazaak_last=dict(last,moves=game['moves'],calls=game['calls'],refused=game['refused'],said=game['said'],handed=game.get('handed'),
                          skipped=game.get('skipped',0),failed=game.get('failed',0),stale=game.get('stale',0),
                          stale_why=game.get('stale_why',[])[-6:])
    self.peer_waiting.insert(0,pazaaks.over_note(own,partner,last,tally))
    self._set(last_action=happened)


def _duel_peer(self,body_id,name=None):
    """The other companion in this game whose body that is (or, while their body is away for a moment, who has
        that name), or None: their partner, or nobody's. Seen 2026-11-16: matched by body alone, the one fought was
        never told it was over, and kept nothing of it."""
    if self.company is None:
        return None
    for controller in self.company.controllers():
        if controller is self:
            continue
        if ((controller.state.get('context') or {}).get('own') or {}).get('id')==body_id or (
                name and controller.profile.snapshot().get('name')==name):
            return controller
    return None


def duel_drawn_on(self,challenger,started):
    """Another companion has drawn on them: they are in it, and say what they say to it."""
    self.duel=dict(started,mine=False,last_look=0.0)
    tally=(self.profile.snapshot().get('rivals') or {}).get(challenger)
    self.peer_waiting.insert(0,duels.drawn_on_note(challenger,tally))
    self._set(last_action=challenger+' has drawn on them: a duel.')


def duel_over(self,own,other,yielded,drawn=False,wager_note=''):
    """A duel they were in is over: it goes into their record, they have the opening to speak, and a little after
        they are asked what they take from it."""
    self.duel=None
    self.bridge.duel_ended=time.monotonic()   # a breather before another (engine.DUEL_REST_SECONDS)
    happened=duels.outcome_words(own,other,yielded,drawn)
    try:
        self._memory().append('noted',happened,how='saw',people=[other],module=self.state['context'].get('module') or '')
    except Exception as error:
        self._set(memory='Memory could not be written: '+str(error)[:160])
    won=None if drawn or not yielded else yielded!=own
    try:
        tally=self.profile.count_bout(other,won)    # the rivalry adds up (idea 2)
    except ValueError:
        tally=None
    note=duels.over_note(own,other,yielded,drawn,tally)
    if wager_note and note.endswith(']'):
        note=note[:-1]+wager_note+']'
    self.peer_waiting.insert(0,note)
    self.lesson_due=(time.monotonic()+LESSON_AFTER,happened,other,won)
    self._set(last_action=happened)


def _maybe_lesson(self,now):
    """What a duel taught them, asked once, a little after it ended (when what was said after it is in the
        conversation too); kept on their sheet for the rest of the journey."""
    if self.lesson_pending and self.lesson_pending[0].done():
        future,against,won=self.lesson_pending
        self.lesson_pending=None
        try:
            got=future.result()
            kept=self.profile.add_lesson(got['lesson'],got['about'],against,won)
            self._set(last_action='They took something from the duel: '+kept['lesson'])
            # What it taught them may change how they fight: they are asked again (idea 1, approved 2026-11-16).
            self.style_stamp='after a lesson'
            self.style_tried=float('-inf')
            self.style_after_lesson=kept
        except Exception as error:
            self._set(last_action='No lesson was taken from the duel: '+str(error)[:120])
    due=self.lesson_due
    if not due or now<due[0] or self.lesson_pending or self.state['mode']!='player2':
        return
    self.lesson_due=None
    profile=self.profile.snapshot()
    client=self.client_factory(profile['game_client_id'])
    if not hasattr(client,'duel_lesson'):
        return
    said='\n'.join(t['role'].replace('assistant','you').replace('user','them')+': '+t['content'] for t in profile['history'][-4:])
    self.lesson_pending=(self.life_executor.submit(self._evidenced,client.duel_lesson,profile,due[1],due[1],said),due[2],due[3])
