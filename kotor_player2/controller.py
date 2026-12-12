"""One game-control owner, optional Player2 decisions, deterministic intent execution."""
from concurrent.futures import ThreadPoolExecutor
import copy
import queue
import random
import threading
import time
from .build import HANDED_SECONDS
from .budget import day_budget
from . import settings as mod_settings
from .settings_page import SettingsPage
from .engine import GameBridge, say
from . import banter
from . import bench
from . import conviction
from . import epilogue
from . import force_bond
from . import heal
from . import interject
from . import jedi
from . import legends
from . import letters
from . import milestones
from . import pack_ui
from . import quest_journal
from . import retire
from . import scout
from . import stealth
from . import trade
from . import voice as voices
from .life import CHAPTER_KEYS, journal
from .persona import INTRODUCTION, bond_seen
from .player2 import Player2Client, Player2Error, shipped_game_id
from .profile import glad, lingering
from . import talk as talking
from .recall import VectorIndex
from .outage import Outage
from .companion_rules import (
    APPRAISE_AGAIN_SECONDS, APPRAISE_KEEP_SECONDS, ARRIVAL_SETTLE, AWAY_REFUSALS, BODY_TAG, CHANGED_STEP,
    CHAT_LOOK_SECONDS, DUEL_LOOK, EVIDENCE_CHARS, EVIDENCE_LINES, FIGHT_VIEW_SECONDS, FOUND_OUT_KINDS,
    FOUND_OUT_SECONDS, GEAR_SITUATION, GOAL_APART_MINUTES, GOAL_DUE_SECONDS, GOAL_OWED,
    GOAL_QUIET_MINUTES, GOAL_REGARD, GOAL_REST_MINUTES, GOAL_TRUST, HAND_BACK_SECONDS, HELD_ACTIONS,
    HELD_SECONDS, HELD_WAIT, KNOWN_CHARS, KNOWN_LINES, KNOWN_LINE_CHARS, KNOWN_PEOPLE, LESSON_AFTER,
    LEVEL_NOT_NOW, LEVEL_RETRY_SECONDS, LEVEL_SITUATION, LIFE_PACE_SECONDS, LIFE_THINK_QUIET, LIFE_TRIES,
    LOYALTY_RETRY, NOTES_NEWEST, NOTICES_KEPT, NOTICE_SECONDS, OPENED_ABOUT, OPENING_CHANCE,
    OPENING_COOLDOWN, OVERHEARD_SETTLE, PLAN_REACH, PLAN_REACH_SOMEONE, PLAN_STEP_SECONDS,
    PLAY_SAVE_SECONDS, PLAY_TICK_MOST, QUEST_AGAIN_SECONDS, QUEST_DUE_SECONDS, QUEST_OWED, SHIP_CHANCE,
    SHIP_KINDS, SHIP_MODULE, SHIP_SETTLE, SILENCE_SECONDS, SINCE_KINDS, SINCE_LOOK, SITUATION_MOST,
    TALK_CLICK_KEPT, TALK_DEED_HURT, TALK_DEED_LAUGHED, TALK_DEED_SCRIPT, TALK_DEED_SECONDS,
    TALK_DEED_SIDE, TALK_DEED_TRIGGER, TASK_MARK, TASK_ROUNDS, THINKING_NOTICE_SECONDS, THREAD_TRUST,
    TOLD_IF_REFUSED, TROUBLED_STEP, TROUBLES_TO_MOVE, UNPROMPTED_SECONDS, WEAR_AGAIN, WEAR_TRIES,
    _HELD_BESIDE_RE, _RALLYING_PEP_RE, _SPATIAL_CLAIM_RE, _claim_active_here, _is_non_factual_claim,
    new_chat_lines, player_words,
)


class Controller:
    # Explicit method bindings keep a single owner for state and scheduling.
    from .companion_memory import (
        _where, _memory, close_memory, _timeline, _journey, _journey_turn, _journey_reset, _body_file,
        _keep_body, _body_back, _retire_memory, _archive_timeline, _sync_host_journey_mark, _memory_line,
        _witness, _spot_bodies, _since_they_spoke, _add_known, _known, _evidenced, _evidence,
        _remember_turn, _index, _index_batch,
    )
    from .companion_conversation import (
        _think, _needs_held_beside, _held_beside, _held_settled, _missed_claim, _answer_early,
        _read_and_answer, _read, _log_reading, _clamp_inner, _post_turn_client, _schedule_post_turn,
        _finish_post_turn, _show_exchange, _journal_row, _talk_extra_rows, _show_turning,
        _show_retire_confirm, _show_more_actions, _show_give, _talk_turn, _talk_over, _note_attempt,
    )
    from .companion_personality import (
        _maybe_stand, _maybe_nature, _maybe_appraise, _write_life, _life_after, _life_sides_done,
        _keep_chapter, _play_clock, _refused, _refusal, _refusals_done, _note_yes, _noted, _move_bond,
        _bond_from_view, _maybe_appraise_again, _take_appraisal, _bond_now, _own_alignment,
        _maybe_discipline,
    )
    from .companion_goals import (
        _goal_facts, _goal_event, _maybe_goal, _maybe_thread, _thread_event, _thread_release,
        _quest_offer, _maybe_quest, _quest_event, _goal_given, _maybe_told, _told_done, _goal_watch,
        _goal_fights, _goal_done, _maybe_goal_said,
    )
    from .companion_initiative import (
        _first_look, _maybe_judge_fight, _opening, _maybe_speak_first, _maybe_find_out, _maybe_raise,
        _maybe_ship_talk, _maybe_diary, _maybe_party_view, _show_journal, _may_speak_unasked,
        _take_opening, _weigh_talk, _finish_weighing, _count_talk_deed,
    )
    from .companion_tasks import (
        _watch_attempt, _take_for_partner, _here, _in_fight, _hold, _step_words, _plan_thing, _plan_step,
        _plan_begin, _plan_drop, _untold, _step_state, _plan_tick, _plan_end, _task_end, _promise_after,
        _promise_end, _maybe_promise_lapse, _task_after, _hold_reflex_for, _carry_out_held, _carried_name,
        _handed_back, _hand, _hand_on_screen,
    )
    from .companion_progression import (
        _starting_choice, _note_start, _maybe_level, _noted_for, _arms_facts, _with_arms, _take_level,
        _maybe_gear, _never_empty_handed, _settled_gear, _gear_stamp, _take_gear, _player_equips,
        _player_levels, _create, _making_show, _making_turn, _finish_creation,
    )
    from .companion_combat import (
        _fight_mode, _maybe_style, _fight_used, _maybe_scout, _maybe_force_heal, _watch_prep, _maybe_heal,
        _maybe_loyalty, _loyal_note, _healed, _wear_handed,
    )
    from .companion_voice import (
        _used_voice_ids, _speak_aloud, _stop_voice, _show_talk_spec, _start_talk_stt, _finish_talk_stt,
        _poll_voice,
    )
    from .companion_activities import (
        _watch_duel, _watch_gift, gift_received, _watch_pazaak, _pazaak_hand_over, _pazaak_over,
        _duel_peer, duel_drawn_on, duel_over, _maybe_lesson,
    )
    from .companion_milestones import (
        _maybe_jedi_sign, _start_jedi_lesson, _finish_jedi_lesson, _start_part_ways, _finish_part_ways,
    )
    from .companion_replies import (
        _finish,
    )

    def __init__(self,root,profile,*,bridge=None,client_factory=Player2Client,company=None,voice_client=None):
        """company: what this companion shares with another one in the same game (company.py): who answers the
        player, hearing each other, and one limit on Player2 calls for both. None for a companion on its own."""
        self.profile=profile
        registration = shipped_game_id(root)
        self.registration_bound = bool(registration)
        if registration:
            profile.bind_registration(registration)
        self.bridge=bridge or GameBridge(root,profile)
        self.company=company
        self._known_partner=''
        self.peer_waiting=[]
        self.duel=None                      # a duel they are in: dict(a, b, against, started, mine, last_look)
        self.pazaak=None                    # a game of pazaak they are playing: dict(partner, calls, pending, last_look, ...)
        self.lesson_due=None                # (when, what happened, against, won): the lesson they are to take from one
        self.lesson_pending=None
        self.diary_pending=None             # (future, whose, newest record entry it covers, where, epoch): an entry being written
        self.diary_last=None                # when the last entry was written, or when they were first seen here
        self.party_view_pending=None        # (future, whose, member, upto, module, epoch): an earned party view being formed
        self.party_view_after=0.0           # real-time pacing before another party view is tried
        self.conviction_pending=None        # (future, whose, line, partner, module, epoch): conviction Persuade check
        self.bench_session=None             # active workbench upgrade session (bench.py)
        self.trade_session=None             # active player-initiated merchant session (trade.py)
        self.loyalty_pending=None           # (future, whose, band, epoch): how far they would go for their partner, being settled
        self.loyalty_tried=float('-inf')
        self.quest_due=None                 # (offered leads, until): they have decided to go after the rest
        self.quest_pending=None             # (future, whose, epoch): the leads being chosen
        self.change_pending=None            # (future, whose, epoch): what following it to the end changed in them
        self.change_again=self.quest_again=None   # when to ask again, after the minute's room turned one away
        self.quest_rng=random.SystemRandom()
        live_default=client_factory is Player2Client
        if live_default:
            # The model service chosen in this program's own settings (backend.py), read under its root.
            client_factory=lambda game_id:Player2Client(game_id,root=root)  # noqa: E731
        if company is not None and company.budget is not None:
            made=client_factory
            client_factory=lambda game_id:self._own_limits(company.budget).guard(made(game_id),self.profile.snapshot()['name'])  # noqa: E731
        else:
            # On their own too, every real call draws on the day's allowance (the owner, 2026-11-16: under 200 joules a
            # day). A stand-in for Player2 in a test does not.
            made=client_factory

            def client_factory(game_id):
                client=made(game_id)
                if getattr(client,'live',False) and not getattr(client,'budget',None):
                    client=self._own_limits(day_budget(root)).guard(client,self.profile.snapshot()['name'])
                return client
        # When the model service stops answering, the player is told in the game (outage.py). Two companions in one
        # game share one watcher, so the player is told once.
        self.outage=(getattr(company,'outage',None) if company is not None else None) or Outage()
        if company is not None:
            company.outage=self.outage
        watched=client_factory

        def client_factory(game_id):
            return self.outage.watch(watched(game_id))
        self.client_factory=client_factory
        self.root=root
        # Whether calls go to the real Player2 (the shared day's budget then shows on the Options page).
        self.client_factory_live=company is None and live_default
        self.voice=voices.VoiceRuntime(client=voice_client,enabled=bool(live_default or voice_client is not None))
        self.settings_page=None
        self.queue=queue.Queue(maxsize=24)
        self.lock=threading.RLock()
        self.stop_event=threading.Event()
        self.executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-text')
        self.pending=None
        self._thinking_noticed=False
        self.epoch=0
        self.intent=dict(kind='wait',target_id=None,skill=None)
        self.explicit_wait=False
        self.area_sweep_ids=set()
        self.area_sweep_active=False
        self.previous_chat=None
        self.last_observe=self.last_chat=self.last_think=0
        self.health_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-health')
        self.health_pending=None
        self.last_health=float('-inf')
        # Memory: the record of the journey, opened on first use beside the profile.
        self.record=None
        self.witness=None
        self.vector_index=VectorIndex()
        self.memory_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-memory')
        # An answer begun while the line is still being read (see _think). Its own worker, so the two overlap.
        self.early_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-early')
        self.held_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-held')
        self.life_executor=ThreadPoolExecutor(max_workers=2,thread_name_prefix='player2-life')
        # A pazaak move has its own worker: queued behind a background call, it came back after the game's own wait
        # had played the turn (seen 2026-11-17, 7 of 11 turns).
        self.table_executor=ThreadPoolExecutor(max_workers=1,thread_name_prefix='player2-table')
        self.life_pending=None              # (future, what is being written, whose life)
        self.last_life=float('-inf')
        self.life_tries={}
        self.life_roll=None                 # set in tests: whether the life about to begin is a Force-sensitive one
        self.held_at=None                   # since when their body has been out of the world, or the game not letting anyone act
        self.making=None                    # the companion being made on the game's own screen: dict(step, picked, rows, opened), or None
        self.ask_read=None                  # (line, the reader's reading of it, how much it asked of them)
        self.favour_due=0                   # their partner has called in a debt: how many more of their lines it holds for
        self.make_in_game=False             # whether one with no character yet is made that way, once the game is in play
        self.last_making=float('-inf')
        self.last_arrival=float('-inf')     # when they were last asked to walk in by themselves
        self.hinted=False                   # whether the player has been shown how to talk to them, this launch
        self.bond_shown=None                # how things stood between the two when the player was last told
        self.to_tell=[]                     # notices waiting their turn on the game's screen, one line each
        self.notice_after=0.0               # no new notice before this: the last one is still on the screen
        self.last_goal_try=float('-inf')    # when they were last asked why their goal matters to them
        self.goal_rng=random.SystemRandom() # what chooses their goal (set in tests)
        self.thread_rng=random.SystemRandom()   # what rolls whether a moment brings them a piece of the hidden answer
        self.jedi_rng=random.SystemRandom() # what rolls Force-sensitivity and per-level Force lessons (jedi.py)
        self.jedi_was_fighting=False
        self.jedi_convo_seq=0
        self.goal_to_say=[]                 # openings they are owed to speak of what is theirs (a want come to them or met, something learned)
        self.last_thread_try=float('-inf')  # when the hidden answer of their life was last asked for
        self.appraise_again=None   # a view they had no room in the minute to form, waiting to be asked again
        self.goal_due=None                  # a want that has arisen and waits for them to be free to say why it matters
        self.told_pending=None              # (future, the want's birth) while it is being read whether they have told it
        self.refusals=[]                    # (future, what was asked) while it is being read whether they refused it
        self.post_turns=[]                  # (future, epoch, whose, before, message, reply, intent, played) async slim classifiers
        self.timeline=None                  # their state at each point of the journey, opened on first use beside the profile
        self.body_seen=None                 # their own character file as last kept: (whose, when it was written)
        self.savepoint_blocked=False
        self.mark_refused=False             # an engine that reports a mark on its saves but would not take ours
        self.out_for_journey=False          # they stepped out because the game stood where nobody was with the player yet
        self.journey_turning=False          # they are being put back just now: where the game stands is not looked at again meanwhile
        self.last_place_look=0.0            # when the game was last asked where it stands with nobody of ours in it
        self.goal_seen=None                 # how things stood at their last look: what has changed since may give rise to one
        self.goal_quiet_from=None           # seconds of play when they were first here, introduced, with nothing set their heart on
        self.task=profile.snapshot().get('task')   # the job they have taken on, as their profile keeps it (None for none)
        self.attempt_suffix=None            # what the next "what happened" asks of them, when not the usual
        self.attempt_of_list=False          # whether what is waiting to be told them is how a list of theirs ended
        self.held_intent=None               # (intent, when): what they agreed to do while their body was away or the game
                                            # was paused; it is done once they can, or they are told it lapsed
        self.to_wear=[]                     # things handed over that the player chose for them to put on (_wear_handed)
        self.heal_after=0                   # no one is seen to again before this (heal.AGAIN)
        self.force_heal_after=0             # no automatic Force recovery again before this (prep.FORCE_HEAL_AGAIN)
        self.fight_set=None                 # (their body, how they fight) as last asked of the game (_fight_mode)
        self.heal_since=None                # (whose wound, when it was first seen) while the game's brain may see to it
        self.fight_pause=0                  # until then the game's brain is off duty: they are using something themselves
        self.style_future=None              # their way of fighting, while it is being stated (fight.py)
        self.discipline_future=None         # what they fight with, while it is being stated (discipline.py)
        self.discipline_tried=float('-inf')
        self.alignment_seen=None            # (when, the game's measure of them) for the holds by side
        self.style_stamp=None               # what they could fight with when it was last stated
        self.style_tried=float('-inf')
        self.fight_used_now=None                # what the game queued for them in the fight now on: dict(feats, powers, items)
        self.item_names={}                  # names of things they have carried, for one used up since
        self.gear_asked=None                # what their partner said next after handing them a thing (_maybe_gear)
        self.handed_at=None                 # when they were last handed a thing; cleared once that has been put to them
        self.gear_look_asked=False          # the look over what they carry now under way was because of what was said
        self.heal_tried=None                # (thing, whose body, their health then): what was last used, to see that it helped
        self.heal_useless=set()             # things the game sorts as healing that did nothing for a wound
        self.plan=[]                        # the steps still to come of a list of actions they set themselves
        self.plan_done=[]                   # what came of the steps so far, in words
        self.step=None                      # the step of that list now being carried out
        self.life_first=None                # a chapter the player asked about before it was written: it is written next
        self.life_recalled=None             # (the player's line, the chapters of their life that came back for it)
        self.life_sides=[]                  # (future, 'asked'|'told', whose and what): small questions being answered
        self.index_pending=None
        self.last_index=0
        self.last_recalled=0
        self.last_level_try=float('-inf')
        # A level they have decided on but could not take at that moment: (their name, the level, their picks, a note).
        # The game lets a level be taken only between conversations and fights, and that comes and goes within
        # seconds; their answer takes longer than that to arrive. It is kept and taken when the game allows.
        self.level_decided=None
        # Equipment: what the engine last reported, and the arrangement they last made up their mind about.
        self.gear_tick_seen=None
        self.gear_considered=None
        self.last_gear_try=float('-inf')
        self.last_bag=float('-inf')
        # Player2 off means the seat is a person's: the companion leaves, and comes back when it is turned on.
        self.away=False
        self.returning=False
        # The reader: whether they have already asked what was meant in this exchange.
        self.asked_meaning=False
        # What the player said while the companion was busy. It waits its turn; it is never dropped.
        self.unanswered=[]
        # The conversation on the game's own screen: None, or where it stands (see _talk_turn).
        self.talk=None
        self.talk_seen=0
        self.talk_wanted=None               # when a click on them was first seen that could not be answered yet
        self.talk_marked=False
        self.talk_client_id=None
        self.recent_talk_labels=[]
        # Their stand between light and dark: where the game last put the player, and when they were last asked.
        self.partner_stood=None
        self.fight_seen=None                # the newest fight in their record that has been looked at (None: not yet here)
        self.last_fight_view=float('-inf')
        self.chance=random.random           # the roll for an opening to speak; replaced in tests
        self.last_spoken=None               # when anything was last said between them (None: not since they got here)
        self.last_unprompted=float('-inf')  # when they last began talking without being spoken to
        self.last_talk_deed=dict(dark=float('-inf'),light=float('-inf'))
        self.attempt_read=None              # (line, the reader's reading of what the player was attempting with it, whether it stated a fact)
        self.found_pending=None             # (future, the things they took on trust that were put to it, whose)
        self.found_seen=None                # the newest thing they had witnessed when that was last asked
        self.last_found=float('-inf')
        self.found_to_raise=None            # a lie they have just found out, which they may bring up themselves
        self.deed_pending=None              # (future, line, side it may count for, how it landed): a line being weighed
        self.own_shift_until=float('-inf')  # until then, a move of the player's alignment is one their own words caused
        self.ship_boarding=None             # (the newest arrival aboard the ship already looked at, when it was first seen)
        self.ship_mark=None                 # the newest record entry there was at the last talk aboard (or when they came)
        self.arrival_seen=None              # the newest arrival and the newest overheard line already looked at
        self.heard_seen=None
        self.heard_latest=(None,0.0)        # the newest overheard line, and when it was first noticed
        self.spoke_mark=None                # the newest record entry there was when they last answered their partner
        self.bodies_seen=set()              # the bodies near them they have already been told of
        self.live_names={}                  # id -> name of creatures seen alive, before death renames them "Remains"
        self.fresh_bodies=[]                # bodies newly seen on ticks before the next chat reply drains them
        self.body_module=None
        self.scout_state=scout.new_state()  # spotted hazards already pinged in this module (scout.py)
        self.last_silence=float('-inf')
        self.last_play_tick=None            # when the play clock last looked
        self.played_unsaved=0.0             # seconds of play not yet written to their profile
        self.last_stand_try=float('-inf')
        self.last_nature_try=float('-inf')
        # Their own sheet as last read from the game, kept across the moments their body is away.
        self.own_seen=None
        self.state=dict(reading='',gear=None,host_items=None,level_options=None,mode='off',autonomy=False,busy=False,connected=False,player2='Not checked yet.',memory='Nothing remembered yet.',
                        last_action='Not connected; the existing demo is untouched.',error='',context={})
        self.thread=threading.Thread(target=self.run,name='companion-control',daemon=True)

    def start(self):
        self.thread.start()

    def snapshot(self):
        with self.lock:
            result=copy.deepcopy(self.state)
        result['profile']=self.profile.snapshot()
        result['profile']['registration_bound']=self.registration_bound
        life=result['profile'].get('life')
        # The panel is told only how much of their life has been written. What it says is theirs to tell, and
        # what is hidden about it never leaves the profile.
        # the journal: only what they have told the player of it, in their own words
        result['profile'].pop('_jedi_roll',None)
        result['profile']['jedi']=jedi.panel_view(result['profile'].get('jedi'))
        result['profile']['force_bond']=force_bond.panel_view(result['profile'].get('force_bond'))
        result['profile']['life']=dict(written=len(life.get('chapters') or {}),of=len(CHAPTER_KEYS),
                                       journal=journal(result['profile'])) if isinstance(life,dict) else None
        result['profile']['bond_words']=bond_seen(result['profile'].get('bond'))  # for the panel; worked out, not saved
        mood=(result['profile'].get('inner'),result['profile'].get('nature'),result['profile'].get('played'))
        result['profile']['still_sore']=lingering(*mood)  # for the panel; worked out, not saved
        result['profile']['still_glad']=None if result['profile']['still_sore'] else glad(*mood)
        result['past_gallery']=retire.load_gallery(self.profile.path.parent)
        result['voice']=self.voice.panel_state(result['profile'])
        try:
            from . import backend, openrouter_catalog
            prov=backend.provider(self.root)
            _,mod_name=backend.openrouter_choice(self.root)
            spend_text=openrouter_catalog.spend_summary(self.root).get('text','') if prov=='openrouter' else ''
            result['ai_service']=dict(provider=prov,model=mod_name,spend_text=spend_text)
        except Exception:
            result['ai_service']=dict(provider='player2',model='',spend_text='')
        return result

    def submit(self,verb,payload=None):
        if verb not in ('configure','mode','connect','chat','autonomy','create','give','equip','level','make_in_game',
                        'stt_start','stt_stop','stt_cancel','tts_stop'):
            raise ValueError('Unknown companion action.')
        self.queue.put_nowait((verb,payload))

    def _set(self,**changes):
        with self.lock:
            self.state.update(changes)

    def _chat(self,message,talk=None):
        """Ask for the companion's reply to a line. talk: what the conversation screen adds to this turn
        (dict(note=..., pick=bool)); the reply then comes with options for the screen."""
        if self.state['mode']!='player2':
            raise ValueError('Select Player2 control before sending a message.')
        if self.pending:
            raise ValueError('The companion is still answering the previous message.')
        if not isinstance(message,str) or not 1<=len(message.strip())<=2000:
            raise ValueError('Message must contain 1-2000 characters.')
        profile=self.profile.snapshot()
        read=getattr(self.bridge,'gear',None)
        if read is not None and self.bridge.guest:
            # What they carry is read afresh for every answer. Seen with Player2 answering on Haiku, 2026-11-15: a
            # pistol handed to them a moment before was in their bag, but their view of it was older, and asked for
            # it back they said, truthfully by what they were shown, that they did not have it.
            try:
                seen=read()
            except Exception:
                seen=None
            if seen:
                self._set(gear=seen)
        if (not message.startswith('[') and profile.get('equipment','companion')=='companion'
                and self.handed_at is not None and time.monotonic()-self.handed_at<HANDED_SECONDS):
            # They were handed something a moment ago, and what they wear is theirs to settle, apart from talk. What
            # their partner says next is put to them when they look over what they carry (_maybe_gear). Once: seen
            # in a hidden game, 2026-11-15, when it was every line, they spoke of their sidearm after each answer.
            self.gear_asked=' '.join(message.split())[:240]
            self.handed_at=None
        client=self.client_factory(profile['game_client_id'])
        context=copy.deepcopy(self.state['context'])
        context['custom_skill_controls_available']=bool(profile['actual_build'] and
            profile['actual_build'].get('custom_skills_supported'))
        if talk:
            context['_recent_option_labels']=list(getattr(self,'recent_talk_labels',()) or ())
        future=self.executor.submit(self._think,client,profile,message,context,talk)
        self.pending=(future,self.epoch,message)
        self._thinking_noticed=False
        self.last_think=time.monotonic()
        if not message.startswith('['):
            self.last_spoken=self.last_think  # the player spoke: no opening to speak first for a while
        self._set(busy=True,error='')

    # The seat: a friend's, or the companion's

    def _step_away(self):
        """Player2 off. The seat is a person's, so the companion leaves the game and nothing of theirs
        stays behind to act. Their character, their sheet and their record are kept."""
        name=self.profile.snapshot()['name']
        module=self.state['context'].get('module') or ''
        left=bool(self.bridge.guest) and self.bridge.leave()
        if left:
            self.away=True
            try:
                self._memory().append('noted',name+' stepped away from the journey.',how='saw',module=module)
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        self.returning=False
        self._plan_drop()
        if self.task:
            self._task_end('Player2 was turned off')
        self.previous_chat=None
        self.gear_tick_seen=None
        self.talk=None
        self.talk_marked=False
        self.talk_client_id=None
        self.recent_talk_labels=[]
        pack_ui.reset(self,unmark_host=True)
        self._set(mode='off',connected=False,context={},gear=None,host_items=None,level_options=None,error='',
                  last_action=(name+' has left the game. ' if left else '')+'Player2 is off: the seat is free for a friend. '+
                  ('This game was started for your companion, so it listens on this PC only: for a friend to join, '
                   'close it and start it again with Player2 off. ' if getattr(self.bridge,'host_local',False) and self.bridge.host else '')+
                  ('Their character and their memory are kept for when you turn Player2 back on.' if left else ''))

    def _seat_must_be_free(self):
        """The owner's ruling (2026-11-12): while a friend holds the seat, the companion is not brought in beside
        them. Turning Player2 on, or connecting, is refused and says why."""
        held=getattr(self.bridge,'seat_held_by_other',None)
        who=held() if held and self.bridge.host and not self.bridge.guest else ''
        if who:
            raise ValueError(who+' holds the party seat, so your companion stays out of the game. Bring your '
                             'companion in once they have left.')

    def _come_back(self):
        """Player2 on again after they stepped away: the same character rejoins."""
        self.away=False
        action=self.bridge.join()
        if self.bridge.guest:
            self.returning=True
            self.previous_chat=self.bridge.guest.cmd('coopchat 30').get('output',[])
            action=self.profile.snapshot()['name']+' is back in the game with the character they left with.'
        self._set(error='',last_action=action)

    def _note_return(self,context):
        """Once they stand in the world again, the record says they were away, so they never claim
        to have seen what happened in between."""
        if not self.returning or not context.get('connected'):
            return
        self.returning=False
        try:
            self._memory().append('noted',self.profile.snapshot()['name']+' rejoined the journey. They were not there for '
                                  'whatever happened while they were away.',how='saw',module=context.get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _maybe_notice(self,context,now):
        """Tell the player, in the game's own notice, when something between the two has changed: trust, regard,
        what is owed, a score held (the forces must show in the game). Held while a menu or a conversation is up,
        and while the last notice is still showing; what changed meanwhile is then told in one."""
        show=getattr(self.bridge,'hint',None)
        if show is None or self.state['mode']=='off':
            return
        profile=self.profile.snapshot()
        seen=self._bond_now(profile)
        if self.bond_shown is None or not profile.get('notices',True) or type(seen['trust']) is not int or type(seen['regard']) is not int:
            self.bond_shown,self.to_tell=seen,[]    # nothing is told of what changed while notices were off
            return
        if not context.get('actions_allowed') or now<self.notice_after:
            return
        if seen!=self.bond_shown:
            self.to_tell=(self.to_tell+talking.notice(profile['name'],self.bond_shown,seen))[-NOTICES_KEPT:]
            self.bond_shown=seen
        if self.to_tell and show(self.to_tell.pop(0),NOTICE_SECONDS):
            self.notice_after=now+NOTICE_SECONDS

    def _tell(self,text):
        """A notice for the player's screen, shown when its turn comes (_maybe_notice)."""
        self.to_tell=(self.to_tell+[text])[-NOTICES_KEPT:]

    def _maybe_hint(self,context,now):
        """Show the player once, as the game's own notice, how to talk to them (the owner, 2026-11-14: "I don't
        actually know how to open a conversation with this npc"). The game says it, not the companion."""
        if self.hinted or self.state['mode']=='off' or not context.get('connected') or not context.get('actions_allowed'):
            return
        name=self.profile.snapshot().get('name')
        show=getattr(self.bridge,'hint',None)
        if not name or show is None:
            return
        self.hinted=True    # once, whether or not this engine could show it
        if show(talking.how_to_talk(name),14):
            self.notice_after=now+14
            self._set(last_action='Showed the player how to talk to them.')

    def _maybe_introduce(self,context,now):
        """Development behaviour: they introduce themselves as soon as they stand beside the player.
        (The shipped game will hold this until the Taris hideout.) Paced like any unprompted speech,
        so a failing backend is not asked again every second."""
        if (self.state['mode']!='player2' or self.pending or not context.get('connected') or
            not context.get('actions_allowed') or now-self.last_think<30):
            return
        profile=self.profile.snapshot()
        if profile.get('sheet') and not profile.get('introduced'):
            self._chat(INTRODUCTION)

    def _maybe_thinking_notice(self, now):
        """Show a short HUD hint once if an interactive reply waits longer than THINKING_NOTICE_SECONDS."""
        if not self.pending or self.pending[0].done() or self._thinking_noticed:
            return
        message = self.pending[2]
        if not isinstance(message, str) or message.startswith('['):
            return
        if self.state.get('mode') != 'player2' or not self.state.get('connected'):
            return
        if now - self.last_think < THINKING_NOTICE_SECONDS:
            return
        self._thinking_noticed = True
        show = getattr(self.bridge, 'hint', None)
        if show is not None:
            name = (self.profile.snapshot().get('name') or 'Your companion').strip() or 'Your companion'
            try:
                show(f'{name} is thinking...', 4)
            except Exception:
                pass

    def _own_limits(self,budget):
        """This companion's own joule choices (their profile) for the budget they share with any other: their own
        share of the day, and whether they think in the background. Read each time a client is made, so that a
        change made in conversation counts from the next call."""
        profile=self.profile.snapshot()
        try:
            budget.member(profile['name'],joules_cap=profile.get('joules_cap'),background=profile.get('background',True))
        except (ValueError,AttributeError):
            pass
        return budget

    def _settings_page(self,now):
        """The mod's page in the game's Options (settings_page.py), kept by one companion of the program: the first
        to join when two share it."""
        if not self.bridge.host or (self.company is not None and self.company.members[:1]!=[self.profile.snapshot()['name']]):
            return
        if self.settings_page is None:
            budget=self.company.budget if self.company is not None and self.company.budget is not None else (
                day_budget(self.root) if self.client_factory_live else None)
            self.settings_page=SettingsPage(
                self.root,
                lambda command:self.bridge.host.cmd(command),
                budget,
                controllers=lambda:(self.company.controllers() if self.company is not None else [self]),
            )
        changed=self.settings_page.tick(now)
        if changed is not None:
            self._set(last_action='Changed on the game\'s Options page (Companions).')

    def apply_companion_setting(self,key,value,context=None):
        """Apply a per-companion mod setting (from Options -> Companions or the Launcher), refresh runtime state,
        and note conduct/autonomy changes in the companion's record so they stay aware of how the two work together."""
        try:
            snap=self.profile.configure({key:value})
        except ValueError as error:
            self._set(error=str(error))
            return False
        title=mod_settings.companion_title(key) if key in mod_settings.COMPANION_DEFAULTS else str(key)
        budget=self.company.budget if self.company is not None and self.company.budget is not None else (
            self.settings_page.budget if self.settings_page is not None else None)
        if budget is not None and key in ('joules_cap','background'):
            try:
                budget.member(snap['name'],joules_cap=snap.get('joules_cap'),background=snap.get('background',True))
            except (ValueError,AttributeError):
                pass
        if key=='tts' and value is False:
            self.voice.stop_speaking(snap.get('game_client_id') or '')
        self._set(error='',last_action=f"Changed in Mod Settings ({snap['name']}): {title.lower()}.")
        told=mod_settings.SETTING_NOTED.get((key,value))
        if told:
            ctx=context if isinstance(context,dict) else (self.state.get('context') or {})
            partner=(ctx.get('leader') or {}).get('name') or 'Their partner'
            try:
                self._memory().append('noted',told.format(name=snap['name'],partner=partner),how='saw',
                                      module=ctx.get('module') or '')
            except Exception as error:
                self._set(memory='Memory could not be written: '+str(error)[:160])
        return True

    def _handle(self,verb,payload):
        if verb=='configure':
            before=self.profile.snapshot()
            after=self.profile.configure(payload)
            if isinstance(payload,dict):
                if payload.get('tts') is False:
                    self.voice.stop_speaking(after.get('game_client_id') or '')
                budget=self.company.budget if self.company is not None and self.company.budget is not None else (
                    self.settings_page.budget if self.settings_page is not None else None)
                if budget is not None and ('joules_cap' in payload or 'background' in payload):
                    try:
                        budget.member(after['name'],joules_cap=after.get('joules_cap'),background=after.get('background',True))
                    except (ValueError,AttributeError):
                        pass
                ctx=self.state.get('context') or {}
                if self.record is not None or ctx.get('connected'):
                    partner=(ctx.get('leader') or {}).get('name') or 'Their partner'
                    for k,v in payload.items():
                        if k in mod_settings.COMPANION_DEFAULTS and not mod_settings._same_choice(before.get(k),after.get(k)):
                            told=mod_settings.SETTING_NOTED.get((k,after.get(k)))
                            if told:
                                try:
                                    self._memory().append('noted',told.format(name=after['name'],partner=partner),
                                                          how='saw',module=ctx.get('module') or '')
                                except Exception:
                                    pass
            self.epoch+=1
            self._set(last_action='Personality/build settings saved privately.',error='')
        elif verb=='tts_stop':
            self.voice.stop_speaking(self.profile.snapshot().get('game_client_id') or '')
        elif verb=='stt_start':
            prof=self.profile.snapshot()
            self.voice.start_listening(prof.get('game_client_id') or '',prof,source='panel',
                                       partner=self._partner_name(),context=self.state.get('context'))
            self._set(error='',last_action='Listening through your microphone...')
        elif verb=='stt_stop':
            send=bool(payload.get('send',True)) if isinstance(payload,dict) else True
            self.voice.finish_listening(self.profile.snapshot().get('game_client_id') or '',send=send)
            self._set(error='',last_action='Transcribing what you said...')
        elif verb=='stt_cancel':
            self.voice.cancel_listening(self.profile.snapshot().get('game_client_id') or '')
            self._set(error='',last_action='Microphone recording cancelled.')
        elif verb=='jedi_class':
            cid=payload.get('class_id') if isinstance(payload,dict) else payload
            jstate=jedi.clean_state(self.profile.snapshot().get('jedi'))
            if cid in jedi.JEDI_BASE_CLASSES:
                jstate['chosen_class']=cid
                jstate['class_chosen_by']='player'
                msg='Chosen '+jedi.JEDI_BASE_CLASSES[cid][0]+' for their next level.'
            else:
                jstate['chosen_class']=None
                jstate['class_chosen_by']='companion'
                msg='Left their Jedi tradition to their own choice at next level.'
            self.profile.set_jedi_state(jstate)
            self.level_decided=None
            self.last_level_try=float('-inf')
            self._set(error='',last_action=msg)
        elif verb=='mode':
            if payload not in ('off','scripted','player2'):
                raise ValueError('Invalid controller mode.')
            if payload!='off' and self.state['mode']=='off':
                self._seat_must_be_free()   # refused before anything changes: the switch stays off
            self.epoch+=1
            self.explicit_wait=False
            self.area_sweep_ids=set()
            self.area_sweep_active=False
            self.intent=dict(kind='follow' if payload=='scripted' else 'wait',target_id=None,skill=None)
            if payload=='off':
                self._stop_voice()
                self._step_away()
                return
            self._set(mode=payload,error='',last_action='Control mode: '+payload)
            if self.bridge.guest:
                try:
                    self.bridge.guest.cmd('coopcancel')
                except RuntimeError as error:
                    if 'no companion' not in str(error):
                        raise  # their body is not in the world yet: there is nothing to cancel
            elif self.away and self.bridge.host:
                self._come_back()
        elif verb=='autonomy':
            if type(payload) is not bool:
                raise ValueError('Autonomy must be true or false.')
            self._set(autonomy=payload,error='')
        elif verb=='make_in_game':
            # A companion with no character yet is made on the game's own screen, as soon as the game is in play.
            self.make_in_game=bool(payload)
            self._set(error='',last_action='A new companion will be chosen in the game.' if payload else 'A new companion is made on the panel.')
        elif verb=='connect':
            if self.pending:
                raise ValueError('Wait for the current answer before connecting the character.')
            if self.state['mode']=='off':
                # With Player2 off the game can still be started for hosting; the companion stays out of it.
                if self.bridge.host:
                    raise ValueError('Player2 is off, so the seat is left for a friend. Choose Scripted or Player2 '
                                     'to bring your companion in.')
                self.bridge.launch_host()
                self._set(error='',last_action='The game is started for you to host. Player2 is off, so the seat is '
                          'free for a friend; choose Scripted or Player2 and connect to bring your companion in.')
                return
            self._seat_must_be_free()
            self.away=False
            # Where the game stands is looked at before they go in, so that they go in as that point has them: a
            # game back from a crash at its last save must not be joined by who they were hours later.
            if self.bridge.host and getattr(self.bridge,'where_in_journey',lambda:None)():
                self._journey(time.monotonic())
                if self.savepoint_blocked and not self.journey_turning:
                    raise ValueError('Cannot join until companion memory matches the loaded save.')
                if not self.profile.snapshot().get('sheet') and self.out_for_journey:
                    self._set(error='',last_action='Nobody travels with you at this point of the journey yet.')
                    return
            existed=bool(self.profile.snapshot()['actual_build'])
            self.bridge.start_chooser=self._starting_choice
            action=self.bridge.join()
            self._set(last_action=action,error='')
            self._note_start(existed)
            if self.bridge.guest:
                self.previous_chat=self.bridge.guest.cmd('coopchat 30').get('output',[])
        elif verb=='chat':
            self._chat(payload)
        elif verb=='create':
            self._create(payload)
        elif verb=='give':
            if not self.bridge.host or not self.bridge.guest:
                raise ValueError('Connect the character first.')
            self._hand(payload)
        elif verb=='equip':
            self._player_equips(payload)
        elif verb=='level':
            self._player_levels(payload)

    def tick(self):
        if self.savepoint_blocked and self.bridge.host:
            now = time.monotonic()
            if now - self.last_place_look > 0.5:
                self.last_place_look = now
                if self.bridge.where_in_journey():
                    self._journey(now)
            return
        try:
            verb,payload=self.queue.get_nowait()
        except queue.Empty:
            pass
        else:
            self._handle(verb,payload)
        self._finish()
        self._poll_voice()
        self._answer_waiting()  # what the player said comes before anything the companion starts by itself
        now=time.monotonic()
        self._maybe_thinking_notice(now)
        self._play_clock(now)
        self._heartbeat(now)
        self._maybe_outage(now)
        self._index(now)
        self._write_life(now)
        self._finish_weighing()
        self._finish_post_turn()
        self._told_done()
        self._refusals_done()
        self._life_sides_done()
        self._making_turn(now)
        self._settings_page(now)
        if self.bridge.host and self.bridge.guest and now-self.last_observe>0.5:
            context=self.bridge.observe()
            if self._journey(now):
                # They are someone, or somewhere in their own life, else than a moment ago, and may have stepped out
                # of the game: this look is over, and the next one begins from how things are now.
                self.last_observe=now
                self._set(context=self.bridge.observe() if self.bridge.guest else dict(connected=False),connected=False)
                return
            self._set(context=context,connected=context.get('connected',False))
            self.last_observe=now
            # The companion never holds up an area exit, whatever mode it is in.
            if self.bridge.ready():
                self._set(last_action='Voted ready for the area exit.')
            if self.state['mode']!='off' and not self._in_fight(context) and self.intent['kind']=='attack' and not getattr(self,'explicit_wait',False):
                self.intent=dict(kind='follow',target_id=None,skill=None)
            if self.state['mode']!='off' and self.intent['kind']=='follow' and not self._in_fight(context) and now>=self.heal_after-heal.AGAIN+heal.HOLD:
                self.bridge.follow()  # in a fight they are fighting: walking after their partner would call them off
            self._witness(context)
            interject.tick_interject(self,context,now)
            self._maybe_jedi_sign(context)
            self._spot_bodies(context)
            self._maybe_scout(context,now)
            self._first_look(context,now)
            self._maybe_hint(context,now)
            self._maybe_notice(context,now)
            self._note_return(context)
            self._carry_out_held(context,now)
            self._talk_turn(context)
            self._hold(context,now)
            if self.task and context.get('module') and self.task.get('module') and context['module']!=self.task['module']:
                self._plan_drop()
                self._task_end('they left the area')
            self._watch_attempt(context,now)
            self._plan_tick(context,now)
            self._maybe_stand(now)
            self._maybe_nature(now)
            self._goal_watch(context,now)
            self._maybe_goal(context,now)
            self._maybe_thread(context,now)
            self._maybe_appraise(context,now)
            self._maybe_judge_fight(context,now)
            self._maybe_appraise_again(context,now)
            self._maybe_promise_lapse(now)
            self._maybe_find_out(context,now)
            self._maybe_raise(context,now)
            milestones.watch(self,context,now)
            letters.watch(self,context,now)
            quest_journal.watch(self,context,now)
            legends.watch(self,context,now)
            epilogue.watch(self,context,now)
            banter.watch(self,context,now)
            self._maybe_goal_said(context,now)
            self._maybe_speak_first(context,now)
            self._maybe_ship_talk(context,now)
            self._maybe_diary(context,now)
            self._maybe_party_view(context,now)
            self._maybe_quest(context,now)
            self._maybe_level(context,now)
            self._maybe_introduce(context,now)
            pack_ui.watch(self,context,now)
            self._wear_handed(context)
            self._maybe_gear(now)
            self._maybe_discipline(context,now)
            self._maybe_style(context,now)
            self._fight_mode(context)
            self._fight_used(context)
            self._maybe_force_heal(context,now)
            self._maybe_heal(context,now)
            self._maybe_loyalty(context,now)
            self._watch_duel(context,now)
            self._watch_pazaak(context,now)
            self._maybe_lesson(now)
            self._watch_gift(context)
            self._watch_prep(context)
            stealth.watch(self,context)
            bench.watch(self,context,now)
            trade.watch(self,context,now)
            conviction.watch(self,context)
        if self.bridge.host and not self.bridge.guest and now-self.last_place_look>2 and hasattr(self.bridge,'where_in_journey'):
            # With nobody of theirs in the game it is still asked where it stands, so that a new game begun
            # meanwhile is known for one before anybody joins it.
            self.last_place_look=now
            if self.bridge.where_in_journey():
                self._journey(now)
                if self.savepoint_blocked:
                    return
        if self.bridge.guest and now-self.last_chat>CHAT_LOOK_SECONDS:
            lines=self.bridge.guest.cmd('coopchat 30').get('output',[])
            fresh=new_chat_lines(self.previous_chat,lines)
            self.previous_chat=lines
            self.last_chat=now
            # Engine chat has no stable message IDs. Only host lines are input;
            # own replies cannot feed back into another completion.
            text='\n'.join(player_words(x.partition(': ')[2]) for x in fresh if x.startswith('HostPlayer: '))
            if text and self.state['mode']=='player2':
                if self.company is not None:
                    self.company.join(self.profile.snapshot()['name'],self)
                if self.company is None or self.company.answers_player(self.profile.snapshot()['name'],text):
                    self.unanswered.append(text)
                else:
                    self._overheard(self._partner_name(),text)   # spoken to the other one: theirs to answer
            if self.company is not None and self.state['mode']=='player2':
                self._hear_companions(fresh)
        self._answer_waiting()
        if (self.state['mode']=='player2' and self.state['autonomy'] and not self.pending and not self.unanswered and
            self.state['context'].get('actions_allowed') and now-self.last_think>=30):
            self._chat('[World observation, not a new player command] Choose a useful next intent from the observed state, or keep the current one. Speak only if you have something useful to say.')

    def _say(self,text,*,delivery='',inner=None):
        """Says it aloud through their character. Another companion in this program is given the whole of it with the
        first chat line, never the halves of a long one (seen 2026-11-17: the other answered half a sentence, "Unless
        what, Dessa? You can't leave a sentence half-stitched.")."""
        self._speak_aloud(text,delivery=delivery,inner=inner)
        company=getattr(self,'company',None)
        own=self.profile.snapshot()['name'] if company is not None else ''
        return say(self.bridge.guest,text,heard=(lambda lines: company.spoke(own,lines)) if company is not None else None)

    def _partner_name(self):
        ctx=self.state.get('context') or {}
        name=' '.join(str((ctx.get('leader') or {}).get('name') or '').split())[:40]
        if not name:
            place=getattr(self.bridge,'last_place',None)
            if isinstance(place,dict):
                name=' '.join(str(place.get('player') or '').split())[:40]
        if name:
            self._known_partner=name
            return name
        return getattr(self,'_known_partner','') or 'your partner'

    def _overheard(self,speaker,words):
        """Something said aloud near them that was not said to them: it goes into their record as heard."""
        try:
            self._memory().append('conversation',speaker+' said: "'+' '.join(words.split())[:500]+'"',how='heard',people=[speaker],
                                  module=self.state['context'].get('module') or '')
        except Exception as error:
            self._set(memory='Memory could not be written: '+str(error)[:160])

    def _hear_companions(self,fresh):
        """What the other companion said aloud: heard and kept; answered when it was said to them by name (company.py
        says when, so that the two of them cannot talk on and on between themselves)."""
        own=self.profile.snapshot()['name']
        self.company.join(own,self)
        for line in fresh:
            speaker,found,words=line.partition(': ')
            if not found or speaker not in self.company.others(own) or not words.strip():
                continue
            words=self.company.whole(speaker,words)
            if words is None:
                continue   # the rest of a line already heard whole
            self._overheard(speaker,words)
            if self.company.answers_peer(own,speaker,words):
                self.peer_waiting.append('['+speaker+', who travels with you and your partner, says to you: "'+
                                         player_words(' '.join(words.split())[:500])+'"]')

    def _answer_waiting(self):
        """Answer what the player has said, as soon as nothing else is being thought over."""
        if self.state['mode']!='player2':
            self.unanswered=[]
            return
        if self.unanswered and not self.pending:
            text=chr(10).join(self.unanswered)[:2000]
            self.unanswered=[]
            if self.talk and self.talk.get('phase')=='typing':
                self.talk=dict(phase='answering')
                self._chat(text,talk=dict(note='',pick=False))
            else:
                self._chat(text)
        elif self.peer_waiting and not self.pending:
            # What the other companion said to them, by name: answered when nothing of the player's is waiting.
            self._chat(self.peer_waiting.pop(0))
            self.peer_waiting=self.peer_waiting[-2:]

    def _maybe_outage(self,now):
        """Tell the player, as the game's own notice, when the model service is not answering and what to do, and
        when it answers again (outage.py)."""
        if self.state['mode']!='player2' or not getattr(self.bridge,'host',None):
            return
        line=self.outage.line(now)
        show=getattr(self.bridge,'hint',None)
        if not line or show is None or not self._notice_seen():
            return
        if show(line,16):
            self.outage.shown(line,now)
            self.notice_after=max(getattr(self,'notice_after',0),now+16)
            self._set(last_action='Told the player: '+line)

    def _notice_seen(self):
        """Whether a notice shown now would be seen: the game is being played, not paused, in a conversation or a
        film, which cover the notice bar (seen in a hidden game, 2026-11-22). Read from the last look when the companion
        is in the game, else asked of the host."""
        context=self.state.get('context') or {}
        if getattr(self.bridge,'guest',None) and 'actions_allowed' in context:
            return bool(context['actions_allowed'])
        try:
            host=self.bridge.host.state('dumpstate 1')
        except (RuntimeError,AttributeError,ValueError,TypeError):
            return False
        return (host.get('screen')=='in_game' and not host.get('paused') and not host.get('conversation')
                and not host.get('movie'))

    def _heartbeat(self,now):
        """Ping Player2 every 60 s while Player2 mode is on, off the game-control loop."""
        if self.health_pending and self.health_pending.done():
            future,self.health_pending=self.health_pending,None
            try:
                said=future.result()
                self._set(player2=said if said.startswith('OpenRouter') else 'Player2 app '+said+' reachable.')
                self.outage.reachable()
            except Exception as error:
                self._set(player2=str(error))
                if isinstance(error,Player2Error):
                    self.outage.failed(error)
        if self.state['mode']!='player2' or self.health_pending or now-self.last_health<60:
            return
        game_id=self.profile.snapshot()['game_client_id']
        if not game_id:
            self._set(player2='No Game Client ID saved.')
            return
        self.last_health=now
        self.health_pending=self.health_executor.submit(lambda:self.client_factory(game_id).health())

    def run(self):
        while not self.stop_event.wait(0.15):
            try:
                self.tick()
            except Exception as error:
                self._set(error=str(error),autonomy=False)
                # Failure must not be replaced by invented AI dialogue.
        self.bridge.close()
        self.executor.shutdown(wait=False,cancel_futures=True)
        self.health_executor.shutdown(wait=False,cancel_futures=True)
        self.memory_executor.shutdown(wait=False,cancel_futures=True)
        self.early_executor.shutdown(wait=False,cancel_futures=True)
        self.held_executor.shutdown(wait=False,cancel_futures=True)
        self.table_executor.shutdown(wait=False,cancel_futures=True)
        self.voice.close(self.profile.snapshot().get('game_client_id') or '')
        self.close_memory()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=12)
        if self.settings_page is not None and self.bridge.host:
            self.settings_page.close()   # the Companions button goes with the program
