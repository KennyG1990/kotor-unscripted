"""Two companions in one game (the owner, 2026-11-16: "an ability to have two companions ... each companion gets its
own generation, faithful to the original system ... see if we can get them to fight each other, to learn from each
other"). Each is a whole companion of its own (its own sheet, record and controller); this is only what they share:

  who answers   a line of the player's that names one of them is theirs to answer; one that names neither goes to
                the one the player last spoke to (the first, to begin with). The other hears it.
  each other    what one says aloud, the other hears and keeps. One answers the other only when named by them, no
                sooner than PEER_GAP seconds after its last answer to them, and no more than PEER_STREAK times in a
                row before the player speaks again, so that two of them cannot talk the joules away between them.
  the budget    one limit on Player2 calls for both (budget.py).
  aboard        between worlds, on the ship, one of them may turn to the other and talk over what they have just been
                through (approved idea 5, 2026-11-16: "Talks between planets"). One talk a boarding, opened by one of
                them (taking turns where both could), with a few more lines each way than PEER_STREAK while it lasts.
                The player may listen or join; the player speaking ends it, and the two of them answer the player.

A name is matched as a whole word, in any case: it is who is being spoken to, not what is meant.
"""
import re
import threading
import time

from .companion_health import HealthClock

PEER_GAP = 15
PEER_STREAK = 2
RELAY_SECONDS = 90   # how long what the one asked says still counts as said to the other
SHIP_STREAK = 3      # answers each way in a talk aboard, before the player speaks
SHIP_LINE_GAP = 3    # aboard, the least time between one's answers to the other (PEER_GAP elsewhere)
SHIP_SECONDS = 240   # how long a talk aboard lasts once begun
SHIP_GAP = 600       # at least this long between two talks aboard
SHIP_YIELD = 30      # the one who opened the last talk waits this long for the other to open this one


def names_in(text, names):
    """The names among these that the text speaks, as whole words, in the order they come in it: the first is the one
    being spoken to (seen 2026-11-16: "Nevdara, what do you make of Cordelle?" was answered by Cordelle)."""
    found = []
    for n in names:
        hit = re.search(r'\b' + re.escape(n) + r'\b', text or '', re.IGNORECASE) if n else None
        if hit:
            found.append((hit.start(), n))
    return [n for _, n in sorted(found)]


class Company:
    def __init__(self, budget=None, clock=time.monotonic):
        self.budget, self.clock = budget, clock
        self.lock = threading.Lock()
        self.health_clock = HealthClock()
        self.members = []          # their names, in the order they joined
        self.by_name = {}          # name: their controller, once they have joined with one
        self.last_addressed = None
        self.relay = None          # (speaker, to, until): the player asked one to speak to the other
        self.streak = {}           # name: answers to the other since the player last spoke
        self.last_peer = {}        # name: when they last answered the other
        self.ship = None           # (opener, other, until): a talk aboard under way
        self.ship_started = float('-inf')
        self.last_opener = None
        self.spoken = {}                    # name -> the chat lines of the last thing they said aloud
        self.opener_before = None
        self.ship_asked = {}       # name: when they first asked to open the coming talk

    def claim_ship_talk(self, name):
        """This companion would open a talk aboard: the other's name if they may, else None. Only one talk a
        SHIP_GAP; the one who opened the last waits SHIP_YIELD for the other to open this one first."""
        with self.lock:
            now = self.clock()
            others = self.others(name)
            if name not in self.members or not others or now - self.ship_started < SHIP_GAP:
                return None
            if name == self.last_opener and now - self.ship_asked.setdefault(name, now) < SHIP_YIELD:
                return None
            other = others[0]
            self.ship_asked.clear()
            self.opener_before = self.last_opener   # whose turn it was, if this talk does not happen after all
            self.last_opener, self.ship_started = name, now
            self.ship = (name, other, now + SHIP_SECONDS)
            self.relay = (name, other, now + RELAY_SECONDS)   # what they say next is said to the other, named or not
            self.streak = {}
            return other

    def release_ship_talk(self, name):
        """The one who opened it said nothing after all (or could not be asked): the talk did not happen."""
        with self.lock:
            if self.ship and self.ship[0] == name:
                self.ship, self.relay = None, None
                self.ship_started = float('-inf')
                # A talk that did not happen does not use up their turn to open one.
                self.last_opener = getattr(self, 'opener_before', None)

    def spoke(self, name, lines):
        """What a companion is about to say aloud, as the chat lines it goes out as (engine.say)."""
        with self.lock:
            self.spoken[name] = [' '.join(str(l).split()) for l in lines or ()]

    def whole(self, name, part):
        """A chat line heard from a companion, as the whole of what they said: the whole line for its first part, None
        for a later part of it (already heard with the first), and the line as it is when it is no part of one."""
        heard = ' '.join(str(part).split())
        with self.lock:
            lines = self.spoken.get(name) or []
        for index, line in enumerate(lines):
            if line == heard:
                return ' '.join(lines) if index == 0 else None
        return heard

    def ship_talk_lately(self):
        """Whether a talk aboard has begun within SHIP_GAP: then this boarding has had its talk."""
        with self.lock:
            return self.clock() - self.ship_started < SHIP_GAP

    def _aboard(self, a, b, now):
        return bool(self.ship) and now < self.ship[2] and {a, b} == set(self.ship[:2])

    def join(self, name, controller=None):
        with self.lock:
            if name and name not in self.members:
                self.members.append(name)
            if name and controller is not None:
                self.by_name[name] = controller

    def depart(self, name):
        """Remove a companion who has parted ways so a newly recruited companion can take the seat cleanly."""
        with self.lock:
            if name in self.members:
                self.members.remove(name)
            self.by_name.pop(name, None)
            self.streak.pop(name, None)
            self.last_peer.pop(name, None)
            self.spoken.pop(name, None)
            self.ship_asked.pop(name, None)
            if self.last_addressed == name:
                self.last_addressed = self.members[0] if self.members else None
            if self.relay and name in self.relay[:2]:
                self.relay = None
            if self.ship and name in self.ship[:2]:
                self.ship = None

    def drop_mark(self, name, raw):
        """Remove a departed companion's part from a multi-companion save mark."""
        parts = self._marks(raw)
        parts.pop(name, None)
        return ';'.join(f'{k}={v}' for k, v in parts.items())

    def controllers(self):
        with self.lock:
            return list(self.by_name.values())

    # The mark a save carries (which point of which journey it was made at): one part a companion, so that each
    # reads its own. Seen in a hidden game, 2026-11-16: with one mark between them, each took the other's for a
    # different journey loaded, put itself back to it, and stepped out of the game.

    @staticmethod
    def _marks(raw):
        if not isinstance(raw, str) or '=' not in raw:
            return {}
        return dict(part.split('=', 1) for part in raw.split(';') if '=' in part)

    def own_mark(self, name, raw):
        """This companion's part of the game's mark, or None. A mark made before there were two (one plain mark) is
        the first companion's."""
        if not isinstance(raw, str) or not raw:
            return None
        if '=' not in raw:
            with self.lock:
                return raw if self.members and self.members[0] == name else None
        return self._marks(raw).get(name)

    def compose_mark(self, name, mark, raw):
        """The game's mark with this companion's part set to theirs, the others' parts kept."""
        parts = self._marks(raw)
        if isinstance(raw, str) and raw and '=' not in raw:
            with self.lock:
                first = self.members[0] if self.members else None
            if first and first != name:
                parts[first] = raw
        parts[name] = mark
        return ';'.join(f'{k}={v}' for k, v in parts.items())

    def others(self, name):
        return [m for m in self.members if m != name]

    def answers_player(self, name, text):
        """Whether this companion is the one to answer this line of the player's. Every member asks; exactly one is
        told yes. The player speaking ends any run of the two of them answering each other."""
        with self.lock:
            named = names_in(text, self.members)
            if len(named) == 1:
                self.last_addressed = named[0]
            elif not named and self.last_addressed not in self.members:
                self.last_addressed = self.members[0] if self.members else None
            self.streak[name] = 0
            self.ship = None          # the player has joined in: from here the two of them answer the player
            if len(named) > 1:
                # Both named: the first named answers, and what they say next counts as said to the other, by name or
                # not (seen 2026-11-16: told to ask the other something, one asked it without the name, and the other
                # never answered).
                self.relay = (named[0], named[1], self.clock() + RELAY_SECONDS)
                return name == named[0]
            return name == (named[0] if named else self.last_addressed)

    def answers_peer(self, name, speaker, text):
        """Whether this companion answers what the other just said aloud."""
        with self.lock:
            now = self.clock()
            relayed = bool(self.relay) and self.relay[:2] == (speaker, name) and now < self.relay[2]
            aboard = speaker != name and self._aboard(speaker, name, now)   # in a talk aboard, said to the other, named or not
            if speaker == name or speaker not in self.members or not (relayed or aboard or names_in(text, [name])):
                return False
            if relayed:
                self.relay = None
            # Aboard, the two of them take turns, so the wait since one's last answer is only the other's reply.
            streak, gap = (SHIP_STREAK, SHIP_LINE_GAP) if aboard else (PEER_STREAK, PEER_GAP)
            if self.streak.get(name, 0) >= streak or now - self.last_peer.get(name, float('-inf')) < gap:
                return False
            self.streak[name] = self.streak.get(name, 0) + 1
            self.last_peer[name] = now
            return True
