"""Shared thresholds and pure text helpers for companion decisions."""
import re


# How far one witnessed event can move the companion's stand between light and dark, on the game's
# scale of 100. The model says how deep an event went; these numbers are the rule it is held to.
# They are first settings, to be confirmed by the owner.
LEVEL_RETRY_SECONDS=2  # how often a level already decided on is tried again while the game is not allowing it
# The host's answers that mean "not at this moment", not "not these picks". Seen with Player2 answering, 2026-11-15:
# with their body out of the world for a scene the host said no_slot; that was taken for a refusal, their decision
# was thrown away and they were asked again, and chose differently.
LEVEL_NOT_NOW=('no_slot','actor_unavailable','busy','the_host_did_not_answer','the_request_was_not_sent')
FIGHT_VIEW_SECONDS=60  # they form a view of at most one fight in this long; fights that end sooner pass without one
# Speaking first. Something gives them an opening; whether they take it is chance, then theirs to decide (they may
# still say nothing). The owner's numbers to change: how likely each opening is to be taken up, how long after
# anything was last said between them before they may speak unasked, how long a silence is an opening, and how
# long after the player stops talking to someone else before it counts as over.
OPENING_CHANCE=dict(overheard=0.6,arrival=0.5,silence=0.2)   # silence lowered from 0.35 by the owner, 2026-11-12
# Time with them in the game is counted in their profile (a mood fades by it). A gap longer than this between two
# looks is not play (the program slept, or was stopped in a debugger), and the count is saved this often.
PLAY_TICK_MOST=5
PLAY_SAVE_SECONDS=30
OPENING_COOLDOWN=90
# A talk aboard (approved idea 5): on the Ebon Hawk, between worlds, one companion turns to the other about what they
# have just been through. The ship is this one module; the other ebo_ modules are the game's own cutscenes.
SHIP_MODULE='ebo_m12aa'
SHIP_KINDS=('fight','fell','conversation','opinion','noted','party','arrival')
SHIP_CHANCE=0.8                     # a boarding with something behind it is not always talked over
LOYALTY_RETRY=120                   # seconds before how far they would go is asked again, after a failure
SHIP_SETTLE=8                      # seconds aboard before one of them turns to the other
# The owner's rule (2026-11-12): they start talking, unasked, no more than once in this long, unless something
# has just happened that changed their view of the player substantially. "Substantially" is read from their own
# judgement of it: it mattered to them as much as anything can (3 of 3), or it shook where they stand.
UNPROMPTED_SECONDS=3600
# What the player says to the companion counts for the player, as a choice counts in any of the game's own
# conversations (the owner's rule, 2026-11-12). Three things, each already measured on the free model:
# - the reader's first reading of the line is the trigger: only a line read as pressure (a threat, an insult,
#   intimidation) or as an offer is weighed at all. It read eight threats of eight as pressure, and ordinary
#   orders and reported speech as something else;
# - a small call of its own then weighs that one line (threat, threat to their life, kindness, sacrifice, or
#   nothing). It weighed eight threats of eight and four kindnesses of four rightly; asked of every line it also
#   called two plain orders threats, which is why it is not asked of every line;
# - a threat they laughed at is not counted, and a threat said lightly (a jest) is counted only if it hurt them.
# The game's own script for such a choice then moves the player. Words alone never run the game's largest step,
# and talk moves the player one way no more than once in TALK_DEED_SECONDS.
TALK_DEED_SCRIPT=dict(threat='k_act_darksml',death_threat='k_act_darkmed',kindness='k_act_lightsml',sacrifice='k_act_lightmed',
                      jest='k_act_darksml')
TALK_DEED_SIDE=dict(threat='dark',death_threat='dark',kindness='light',sacrifice='light',jest='dark')
TALK_DEED_HURT=('stung','uneasy')                        # a jest counts only when it landed like this
TALK_DEED_TRIGGER=dict(pressure='dark',offer='light')   # the reader's reading of the attempt -> the side it may count for
TALK_DEED_LAUGHED=('pleased','warmed')                   # a "threat" that landed like this was a joke between them
TALK_DEED_SECONDS=300
# Several actions in one reply (the owner's ruling, 2026-11-12): the first is sent to the game at once, the next
# when the one before is done. If one fails, the rest are dropped and they are told what happened.
NOTICE_SECONDS=6       # how long one notice stays on the game's screen before the next may follow
# What a goal met moves between the two (goal.py). Brought to the place they had set their heart on, they owe their
# partner for it; fights come through side by side earn trust. Fixed steps, each kept with its cause.
GOAL_OWED=2
QUEST_OWED=2           # what their partner going where their own questions led is owed, once it is settled
QUEST_DUE_SECONDS=300  # a quest they have decided on waits this long for them to be free to choose its leads
# Choices nobody prompted (night-run queue item 4): what is looked up for them, by meaning, besides the newest notes.
LEVEL_SITUATION=('What I have learned I need to get better at: what my partner asked of how I train or fight or what '
                 'I should learn, lessons from fights and duels, and skills or powers I lacked when they were needed.')
GEAR_SITUATION=('What I should wear, carry or fight with: weapons, armour and things my partner gave me or asked me to '
                'use, and how fights went with what I had.')
SITUATION_MOST=6   # memories found for such a choice
NOTES_NEWEST=3     # and the newest of their own notes, whatever they are about
APPRAISE_AGAIN_SECONDS=20   # a view of a fight or a deed turned away for the minute's room: asked again after this
APPRAISE_KEEP_SECONDS=180   # and kept that long from when it was first turned away; after that the moment has passed
QUEST_AGAIN_SECONDS=20   # the choosing, or what the end of it changed in them, turned away for the minute's room: asked again after this
GOAL_TRUST=3
GOAL_REGARD=3
GOAL_REST_MINUTES=10    # of play, after a want is met, before anything gives rise to another
GOAL_QUIET_MINUTES=12   # of play with nothing set their heart on and nothing giving rise to it: one comes by itself
GOAL_DUE_SECONDS=120    # a want that has arisen waits this long for them to be free to say why; then it passes
GOAL_APART_MINUTES=5    # of play between one want coming to them and the next: two do not come at once
THREAD_TRUST=4          # what learning the whole of the hidden answer beside their partner earns, with its cause
# Seen in a hidden game, 2026-11-14: the game reports the new world while its screen is still black, and a notice
# shown then is over before the player can see anything. A goal met by arriving is told, and spoken of, this long after.
ARRIVAL_SETTLE=5
NOTICES_KEPT=6         # notices waiting their turn; older ones are let go
TALK_CLICK_KEPT=20     # seconds a click on them is kept while they are busy; after that it is no longer wanted
WEAR_TRIES=4           # times a thing the player chose for them is tried before it is left in their bag
WEAR_AGAIN=3           # seconds between those tries
PLAN_REACH=2.5         # paces: within this of a thing, they have reached it
PLAN_REACH_SOMEONE=3.5 # and of a person, who is not walked into (seen in a hidden game: they stop 2.6 from Trask)
PLAN_STEP_SECONDS=12   # what a step may take, beyond a second for every pace it was away
# A job they have taken on is carried forward a set of steps at a time: after each set they are told what came of
# it and set the next. It ends when they say it is done, when a step fails, when their partner has them stop or
# gives a new order, when they leave the area, and in any case after this many sets, so that nothing runs for ever.
TASK_ROUNDS=6
# A lie found out later. What they have seen and heard is set against what they were told and took on trust, by a
# small call of its own: only when there is something new to set against it, and no more often than this.
FOUND_OUT_SECONDS=45
FOUND_OUT_KINDS=('conversation','fight','fell')   # what the game showed them of the player: words to others, and deeds
TASK_MARK='Your job is still:'
# Their autobiography is written in the background, one small call at a time, never while they are answering.
LIFE_PACE_SECONDS=60   # between one piece of their life and the next
LIFE_THINK_QUIET=30    # quiet seconds after player/companion speech before starting life background work
LIFE_TRIES=3           # a piece the model cannot write this many times is left as its plain bones
SILENCE_SECONDS=240
OVERHEARD_SETTLE=6
CHANGED_STEP=10       # an event they could not live through and stay the same
TROUBLED_STEP=5       # the last of several events that each left a mark
TROUBLES_TO_MOVE=3    # how many such marks, leaning the same way, before the stand moves


# How often the game's chat is looked at for something the player has typed. It was two seconds,
# which alone put up to two seconds in front of every reply.
CHAT_LOOK_SECONDS=0.5


def new_chat_lines(previous,current):
    """The lines in the chat that were not there at the last look. previous None means there has been
    no look yet, so nothing counts as new; an empty previous means the chat was empty at the last
    look, so everything in it now is new (the first thing said in a session must not be lost)."""
    if previous is None:
        return []
    for count in range(min(len(previous),len(current)),0,-1):
        if previous[-count:]==current[:count]:
            return current[count:]
    return current


# What the game says when it cannot take an action yet: their body is away for a moment, or the host is paused or
# in a menu. Such an action is held and done once it can be (Controller._carry_out_held), for so long.
HELD_ACTIONS = ('Intent remembered', 'Intent deferred')
TOLD_IF_REFUSED = ('gift', 'duel', 'pazaak', 'use_item', 'use_power', 'stealth', 'upgrade', 'shop')   # refused as they set about it: they are told, so they do not speak as if it was done
HELD_SECONDS = 90
# What the game says when their body has just left the world for a scene of its own: held, as above.
AWAY_REFUSALS = ("that player's character is not here",)
# What happened around them since they last spoke, put with the player's next line (persona.since_note): the kinds,
# and how many of the newest entries are looked at for it.
KNOWN_PEOPLE = 6        # people around them or named, whose place in their record is shown (_known)
KNOWN_LINES = 2         # lines of the record about each
KNOWN_LINE_CHARS = 220  # each cut to this (seen 2026-11-23 in the trace: the section ran a median 6,032 characters)
KNOWN_CHARS = 1200      # and all of them together
EVIDENCE_LINES = 4      # memories that bear on a life call's own situation, at most (_evidenced)
EVIDENCE_CHARS = 900    # and their size
SINCE_KINDS = ('arrival', 'fight', 'fell', 'party', 'conversation')


def player_words(text):
    """What someone typed, with square brackets turned into round ones.

    A line in square brackets is the game's own note to the companion ("[The player has just handed you ...]"), and
    typed chat reaches the companion on the same channel. A player's "[smiles]" or "[OOC]" is still read as theirs, and
    nothing they type can pass for the game speaking (AiLive's memory audit #884 found the same forgery)."""
    return str(text).replace('[', '(').replace(']', ')')


# What an opening of theirs was about, as their own history keeps it. Every kind of opening has one (seen 2026-11-18
# on gpt-oss-120b: a quest decided on was said aloud, then KeyError('quest') before it was kept).
OPENED_ABOUT = dict(overheard='what you had just heard', arrival='the place you had come to', silence='the quiet',
                    found_out='something they had told you that you had found to be untrue',
                    goal='something you had set your heart on, now done',
                    want='something that had just come to matter to you',
                    thread='something you had just learned about your own past',
                    quest='going after the rest of what happened in your own past',
                    milestone='what the two of you have just come through')
SINCE_LOOK = 12
BODY_TAG = 'body bag'   # the game's own tag for what is left where someone died
DUEL_LOOK = 1.0          # how often a duel's standing is asked of the game
LESSON_AFTER = 20        # seconds after a duel before they are asked what they take from it
HAND_BACK_SECONDS = 15   # the empty-hand reflex waits this long while a thing in their hand is handed back


HELD_WAIT=20   # seconds the reply waits for the verdict begun beside the reading, once that reading is back
THINKING_NOTICE_SECONDS = 4.0

_HELD_BESIDE_RE = re.compile(
    r'(\([^)]{6,}\)|\*[^*]{4,}\*|\b(?:narrator|system\s+note|game\s+note|credits?|pazaak|'
    r'(?:gave|given|handed|lent|paid|sent)\s+(?:you|me|them)|won\s+off|owe\s+me|you\s+owe|give\s+back)\b)',
    re.I,
)

_SPATIAL_CLAIM_RE = re.compile(r'\b(here|this ship|this room|aboard|around here|in this place)\b', re.I)
_RALLYING_PEP_RE = re.compile(r"\b(only survivors|job to survive|make it out|stay alive|nobody else left|got this)\b", re.I)


def _is_non_factual_claim(line, read_kind=''):
    """True for offers or figurative survival/rallying pep-talk that should never be stored as factual claims to debunk."""
    if read_kind == 'offer':
        return True
    s = ' '.join(str(line or '').split())
    if _RALLYING_PEP_RE.search(s) and len(s.split()) <= 26:
        return True
    return False


def _claim_active_here(claim_entry, cur_module):
    """Filter out location-bound spatial remarks (`here`, `this ship`, etc.) once the party has travelled to another planet/ship."""
    raw = str(claim_entry.get('line') or '')
    c_mod = str(claim_entry.get('module') or '').strip().lower()
    cur = str(cur_module or '').strip().lower()
    if c_mod and cur and c_mod[:3] != cur[:3] and _SPATIAL_CLAIM_RE.search(raw):
        return False
    return True
