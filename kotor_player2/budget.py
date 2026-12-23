"""A limit on Player2 calls shared by every companion in the game, so that two of them cost no more than the player
allows (the owner, 2026-11-16: two companions, "with an LLM call limit so we don't blow through joules").

Calls are of two kinds:

  answering   what the player is waiting on or the game needs now: a reply, a reading of a line, a level, gear,
              a character being written. These wait for room (up to WAIT_SECONDS, or WAITS) and are never dropped for being
              many; the player would otherwise be left with no answer.
  background  what a companion does on its own time: chapters of its life, appraisals, the hidden thread, readings
              of whether something was told. These are taken only while the minute is less than half spent, and
              are otherwise refused at once; the companion program already treats a refused call as one to try
              later or let go.

Below the joule floor nothing is called at all. The counts are kept per companion for the panel and the logs.

A day's allowance (the owner, 2026-11-16: "reduce joules consumption to less than 200j / real time day, so I can
recover them"): every companion in the game, and every test run, share DAILY_JOULES a calendar day. What a day has
spent is the larger of how far the balance has fallen since the day began and CALL_JOULES for every call made (the
balance can be read late). Background calls stop once DAY_BACKGROUND_SHARE of the day is spent; every call stops when
all of it is. The companions still follow and fight then (the engine does that); they only go quiet until tomorrow.

The numbers are the mod's own settings (settings.py: the game's Options page, Companions), shared by every companion.
Each companion may also have its own (its profile, set in conversation with them): its own joules a day, counted
from its own calls, and whether it thinks in the background at all (member()).
"""
from collections import deque
from datetime import date
import json
import math
import os
from pathlib import Path
import threading
import time

from .player2 import Player2Error

PER_MINUTE = 6           # calls a minute for each companion in play (20 before the day's allowance, 2026-11-16)
# With two, 6 a minute between them crowded out what the player was waiting on (seen 2026-11-17 on GPT-6 Luna: a talk
# aboard never began, 16 and 12 calls refused in one run, and a reply waited 30 s for room and was dropped). The owner,
# 2026-11-17: "Raise it for two". The day's allowance is the same for any number of them.
ACTIVE_SECONDS = 300     # a companion who has asked for a call within this long counts as in play
DAILY_JOULES = 200       # joules a calendar day for every companion together; KOTOR_PLAYER2_JOULES_PER_DAY overrides it
CALL_JOULES = 0.5        # what a call is counted as at least: measured over 1,380 calls on 2026-11-16, 0.49 on average
DAY_BACKGROUND_SHARE = 0.5   # background calls only while less than this share of the day is spent
BACKGROUND_SHARE = 0.5   # background calls only while the minute holds fewer than this share of PER_MINUTE
WAIT_SECONDS = 30        # how long a call the player is waiting on may wait for room
# Some answering calls wait longer or shorter than WAIT_SECONDS. A character being written waits a whole minute, so it
# always finds room: seen 2026-11-17, two companions written at once, each sheet retried after Player2 turned one away,
# used the six calls of the minute, and the next waited 30 s, found none, and no character was made. A pazaak turn
# waits less than the game's own 20 s before it plays the turn itself.
WAITS = {'companion_character': 61, 'companion_pazaak': 12, 'sandbox_bot_reply': 0}
JOULES_LOOK_SECONDS = 30 # how often the balance is looked at, when there is a floor
# A pazaak turn is not background: the player is at the table waiting on it. As background it got half the minute
# (three calls at the default six), and a refused turn handed the whole match to the game after about three moves.
BACKGROUND = frozenset(('companion_life_chapter', 'companion_life_bones', 'companion_life_asked', 'companion_life_told',
                        'companion_appraisal', 'companion_thread', 'companion_told', 'companion_weigh',
                        'companion_found_out', 'companion_goal', 'companion_refused', 'companion_stand',
                        'companion_ship_talk', 'companion_diary', 'companion_loyalty', 'companion_quest', 'companion_quest_change',
                        'companion_epilogue', 'companion_legend_cameo', 'companion_party_banter', 'companion_homecoming',
                        'companion_fight_style', 'companion_discipline', 'companion_nature', 'companion_letter',
                        'companion_interject', 'companion_bout_callout', 'companion_party_view', 'companion_duel_lesson',
                        'companion_conviction', 'companion_post_turn'))
INTERACTIVE_QUIET_SECONDS = 20.0
POST_TURN_READERS = frozenset(('companion_weigh', 'companion_life_told', 'companion_life_asked',
                               'companion_told', 'companion_refused', 'companion_conviction', 'companion_found_out',
                               'companion_post_turn'))


def _finite_num(value):
    return float(value) if (type(value) in (int, float) and math.isfinite(value)) else None


class OverBudget(Player2Error):
    """A call the shared limit would not let through. minute: refused only for the minute's room (it may be asked
    again shortly); otherwise the day, a companion's own share or the balance stopped it."""

    def __init__(self, message, minute=False):
        super().__init__(message)
        self.minute = minute


class CallBudget:
    def __init__(self, per_minute=PER_MINUTE, *, floor=None, joules=None, clock=time.monotonic, sleep=time.sleep,
                 daily=None, day_file=None, today=date.today, day_share=DAY_BACKGROUND_SHARE,
                 interactive_quiet=INTERACTIVE_QUIET_SECONDS):
        """floor and joules: a joule balance below which nothing is called, and how to read the balance.
        daily: joules a calendar day for all of them (None: no allowance); day_file: where the day is kept, so that
        a restart does not begin it again."""
        if type(per_minute) is not int or per_minute < 1:
            raise ValueError('per_minute must be a whole number of calls, at least 1.')
        if daily is not None and (_finite_num(daily) is None or daily < 0):
            raise ValueError('daily must be a finite non-negative number or None.')
        if _finite_num(day_share) is None or day_share < 0 or day_share > 1:
            raise ValueError('day_share must be a finite number between 0 and 1.')
        if floor is not None and (_finite_num(floor) is None or floor < 0):
            raise ValueError('floor must be a finite non-negative number or None.')
        self.per_minute, self.floor, self.joules = per_minute, floor, joules
        self.daily, self.day_file, self.today = daily, Path(day_file) if day_file else None, today
        self.day_share = day_share
        self.interactive_quiet = float(interactive_quiet)
        self.day = None
        self.members = {}                     # who: dict(cap=joules a day of their own or None, background=bool)
        self.clock, self.sleep = clock, sleep
        self.lock = threading.Lock()
        self.calls = deque()                  # when each call in the last minute was let through
        self.asking = {}                      # who: when they last asked for a call (how many are in play)
        self.counts = {}                      # who: dict(made, refused)
        self.balance, self.balance_at = None, float('-inf')
        self._interactive_waiting = 0
        self._last_interactive = float('-inf')

    def _forget_old(self, now):
        while self.calls and now - self.calls[0] >= 60:
            self.calls.popleft()

    def _poor(self, now):
        if self.joules is None:
            return False
        if now - self.balance_at >= JOULES_LOOK_SECONDS:
            self.balance_at = now
            try:
                self.balance = _finite_num(self.joules())
            except Exception:
                self.balance = None           # an unreadable balance does not stop the companions
        return self.floor is not None and self.balance is not None and self.balance < self.floor

    def _day(self, now):
        """Today's record: dict(date, start, calls), read from day_file when it is today's, begun afresh otherwise."""
        today = self.today().isoformat()
        if self.day and self.day['date'] == today:
            return self.day
        day = None
        if self.day_file:
            try:
                day = json.loads(self.day_file.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                day = None
        if not isinstance(day, dict) or day.get('date') != today:
            self.balance_at = float('-inf')
            self._poor(now)                                # the balance as the day begins
            day = dict(date=today, start=self.balance, calls=0)
        else:
            day = dict(day)
            day['start'] = _finite_num(day.get('start'))
            raw_calls = day.get('calls')
            day['calls'] = int(raw_calls) if (_finite_num(raw_calls) is not None and raw_calls >= 0) else 0
        raw_by = day.get('by')
        if isinstance(raw_by, dict):
            day['by'] = {
                str(k): int(v)
                for k, v in raw_by.items()
                if _finite_num(v) is not None and v >= 0
            }
        else:
            day['by'] = {}                                 # who: calls they made today
        self.day = day
        return day

    def _keep_day(self):
        if self.day_file and self.day:
            try:
                self.day_file.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.day_file.with_suffix('.tmp')
                tmp.write_text(json.dumps(self.day, allow_nan=False), encoding='utf-8')
                os.replace(tmp, self.day_file)
            except OSError:
                pass                                       # kept in memory; a restart would begin the day again

    def spent_today(self, now=None):
        """Joules today has cost, as far as can be told (see the module's note). 0 without an allowance."""
        if not self.daily:
            return 0.0
        now = self.clock() if now is None else now
        day = self._day(now)
        start = _finite_num(day.get('start'))
        bal = _finite_num(self.balance)
        if start is None and bal is not None:
            day['start'] = start = bal                     # the balance could not be read when the day began
        fallen = max(0.0, start - bal) if (start is not None and bal is not None) else 0.0
        calls_val = int(day['calls']) if (_finite_num(day.get('calls')) is not None and day['calls'] >= 0) else 0
        return max(fallen, calls_val * CALL_JOULES)

    def spent_by(self, who, now=None):
        """Joules today counted to one companion: CALL_JOULES for each call they made (the balance cannot say whose
        a joule was)."""
        if not self.daily:
            return 0.0
        day = self._day(self.clock() if now is None else now)
        return day['by'].get(who, 0) * CALL_JOULES

    def member(self, who, *, joules_cap=None, background=True):
        """One companion's own limits, from their profile: joules_cap, joules a day of their own (None: only the
        shared day); background, whether they think in the background at all."""
        if joules_cap is not None and (_finite_num(joules_cap) is None or joules_cap <= 0):
            raise ValueError('A companion\'s own joules a day is a number above 0, or none.')
        with self.lock:
            self.members[who] = dict(cap=joules_cap, background=bool(background))

    def configure(self, *, daily=None, per_minute=None, day_share=None, floor=None, set_floor=False):
        """The mod's settings changed (settings.py): the new numbers apply from the next call."""
        if daily is not None and (_finite_num(daily) is None or daily < 0):
            raise ValueError('daily must be a finite non-negative number or None.')
        if per_minute is not None and (type(per_minute) is not int or per_minute < 1):
            raise ValueError('per_minute must be a whole number of calls, at least 1.')
        if day_share is not None and (_finite_num(day_share) is None or day_share < 0 or day_share > 1):
            raise ValueError('day_share must be a finite number between 0 and 1.')
        if set_floor and floor is not None and (_finite_num(floor) is None or floor < 0):
            raise ValueError('floor must be a finite non-negative number or None.')
        with self.lock:
            if daily is not None:
                self.daily = daily
            if per_minute is not None:
                self.per_minute = per_minute
            if day_share is not None:
                self.day_share = day_share
            if set_floor:
                self.floor = floor

    def _over_day(self, now, background, who=''):
        mine = self.members.get(who)
        if background and mine and not mine['background']:
            return f'{who} does not think in the background (their own choice, set in conversation with them).'
        if not self.daily:
            return None
        self._poor(now)                                    # keeps the balance fresh, floor or not
        spent = self.spent_today(now)
        if spent >= self.daily:
            return f"Today's Player2 allowance ({self.daily:g} joules) is used up; they are quiet until tomorrow."
        if background and spent >= self.daily * self.day_share:
            if not self.day_share:
                return 'Background thinking is off for every companion (the mod\'s settings).'
            return f"Background calls stop once {self.day_share:.0%} of today's {self.daily:g} joules is spent."
        if mine and mine['cap'] is not None and self.spent_by(who, now) >= mine['cap']:
            return f"{who}'s own share of today ({mine['cap']:g} joules) is used up; they are quiet until tomorrow."
        return None

    def _count(self, who, key):
        self.counts.setdefault(who, dict(made=0, refused=0))[key] += 1

    def take(self, name, who=''):
        """Let one call through, or raise OverBudget. name: the call's kind (companion_decision and so on). Returns
        the call's stamp, for give_back."""
        background = name in BACKGROUND
        cname = str(name or '')
        default_wait = 0 if (cname.startswith(('sandbox_', 'lieutenant_')) or cname == 'signature_lieutenant') else WAIT_SECONDS
        patience = WAITS.get(name, default_wait)
        waited_from = self.clock()
        waiting = False
        try:
            while True:
                with self.lock:
                    now = self.clock()
                    self._forget_old(now)
                    if self._poor(now):
                        self._count(who, 'refused')
                        raise OverBudget(f'Player2 calls stopped: the balance is below {self.floor} joules.')
                    over = self._over_day(now, background, who)
                    if over:
                        self._count(who, 'refused')
                        raise OverBudget(over)
                    if background:
                        if self._interactive_waiting > 0:
                            self._count(who, 'refused')
                            raise OverBudget(f'Interactive reply waiting; {name} deferred.', minute=True)
                        if (name not in POST_TURN_READERS and self.interactive_quiet > 0
                                and now - self._last_interactive < self.interactive_quiet):
                            self._count(who, 'refused')
                            raise OverBudget(f'Player conversation active; {name} deferred.', minute=True)
                    self.asking[who] = now
                    limit = self.minute_limit(now)
                    room = (max(limit * BACKGROUND_SHARE, limit - 1) if name in POST_TURN_READERS and limit > 1 else limit * BACKGROUND_SHARE) if background else float(limit)
                    if len(self.calls) < room:
                        self.calls.append(now)
                        self._count(who, 'made')
                        if not background:
                            self._last_interactive = now
                        if self.daily:
                            self.day['calls'] += 1
                            self.day['by'][who] = self.day['by'].get(who, 0) + 1
                            self._keep_day()
                        return now
                    if background or now - waited_from >= patience:
                        self._count(who, 'refused')
                        raise OverBudget(f'Call limit reached ({limit} a minute for all companions); '
                                         f'{name} was not made.', minute=True)
                    if not background and not waiting:
                        self._interactive_waiting += 1
                        waiting = True
                    wait = 60 - (now - self.calls[0])
                self.sleep(max(0.05, min(wait, patience - (now - waited_from), 1.0)))
        finally:
            if waiting:
                with self.lock:
                    self._interactive_waiting = max(0, self._interactive_waiting - 1)

    def minute_limit(self, now=None):
        """Calls a minute for all of them together: per_minute for each companion who has asked within ACTIVE_SECONDS,
        at least one's worth."""
        now = self.clock() if now is None else now
        with_us = sum(1 for at in self.asking.values() if now - at < ACTIVE_SECONDS)
        return self.per_minute * max(1, with_us)

    def give_back(self, stamp, who=''):
        """A call that was let through got no answer at all (Player2 turned it away, or it never reached a model): it
        cost nothing, so it no longer counts against the minute or the day (the owner, 2026-11-17: "you can only eat
        3 meals a day. But if you go and you try to get food and they don't give you any, then you didn't eat")."""
        with self.lock:
            try:
                self.calls.remove(stamp)
            except ValueError:
                pass                                       # already older than the minute
            mine = self.counts.setdefault(who, dict(made=0, refused=0))
            mine['made'] = max(0, mine['made'] - 1)
            mine['unanswered'] = mine.get('unanswered', 0) + 1
            if self.daily and self.day:
                self.day['calls'] = max(0, self.day['calls'] - 1)
                self.day['by'][who] = max(0, self.day['by'].get(who, 0) - 1)
                self._keep_day()

    def guard(self, client, who=''):
        """The same client, with every structured call it makes counted against this budget. Only a call a model
        answered stays counted; one that got no answer is given back (give_back), and the companion asks again."""
        if getattr(client, 'budget', None) is self:
            return client
        real = client._structured

        def limited(messages, name, *rest, **named):
            stamp = self.take(name, who)
            try:
                return real(messages, name, *rest, **named)
            except Player2Error as error:
                if not isinstance(error, OverBudget) and not getattr(error, 'answered', True):
                    self.give_back(stamp, who)
                raise
        client._structured = limited
        client.budget = self
        return client

    def snapshot(self):
        with self.lock:
            self._forget_old(self.clock())
            return dict(per_minute=self.per_minute, minute_limit=self.minute_limit(), last_minute=len(self.calls), counts={k: dict(v) for k, v in self.counts.items()},
                        balance=self.balance, floor=self.floor, daily=self.daily, day_share=self.day_share,
                        spent_today=round(self.spent_today(), 1) if self.daily else None,
                        by={who: dict(spent=round(self.spent_by(who), 1), **limits) for who, limits in self.members.items()}
                        if self.daily else {})


_DAYS = {}
_DAYS_LOCK = threading.Lock()


def day_budget(root, *, per_minute=None, floor=None):
    """The one budget everything in this program shares for the day, kept in local/player2/joules-today.json under
    root (a second companion, a test tool and play in one program all draw on the same day). Its numbers are the
    mod's settings (settings.py) unless a test tool gives its own per_minute or floor."""
    from .settings import GlobalSettings
    day_file = Path(root) / 'local' / 'player2' / 'joules-today.json'
    with _DAYS_LOCK:
        budget = _DAYS.get(str(day_file))
        if budget is None:
            chosen = GlobalSettings(root).snapshot()
            budget = _DAYS[str(day_file)] = CallBudget(per_minute or calls_per_minute(chosen['calls_per_minute']),
                                                       floor=floor if floor is not None else chosen['joule_floor'],
                                                       joules=lambda: joules_balance(root), daily=daily_joules(chosen['joules_per_day']),
                                                       day_file=day_file, day_share=chosen['background_share'])
            budget.forced = dict(per_minute=per_minute, floor=floor)
        return budget


def apply_settings(budget, chosen):
    """The mod's settings were changed on the game's Options page: the shared budget takes them now (what a test
    tool set for itself stays)."""
    forced = getattr(budget, 'forced', {})
    budget.configure(daily=daily_joules(chosen['joules_per_day']),
                     per_minute=forced.get('per_minute') or calls_per_minute(chosen['calls_per_minute']),
                     day_share=chosen['background_share'],
                     floor=forced['floor'] if forced.get('floor') is not None else chosen['joule_floor'], set_floor=True)


def calls_per_minute(chosen=PER_MINUTE):
    """Calls a minute for each companion: KOTOR_PLAYER2_CALLS_PER_MINUTE when set to a whole number, the mod's setting
    otherwise. For the test tools, whose checks ask in bursts no player makes (seen 2026-11-22 in GitHub's cloud on
    eight models: replies refused at 6 a minute and counted as faults of the model)."""
    try:
        value = int(os.environ.get('KOTOR_PLAYER2_CALLS_PER_MINUTE', ''))
        return value if value > 0 else chosen
    except ValueError:
        return chosen


def daily_joules(chosen=DAILY_JOULES):
    """The day's allowance: KOTOR_PLAYER2_JOULES_PER_DAY when set to a number, the mod's setting otherwise."""
    try:
        value = float(os.environ.get('KOTOR_PLAYER2_JOULES_PER_DAY', ''))
        return value if (math.isfinite(value) and value > 0) else chosen
    except ValueError:
        return chosen


def joules_balance(root=None):
    """The player's Player2 joule balance, or None when the app cannot say. None too while OpenRouter answers
    (backend.py): a Player2 balance then says nothing of what calls cost, and its floor must not stop them."""
    from urllib.request import ProxyHandler, Request, build_opener
    from .backend import provider
    try:
        if provider(root) != 'player2':
            return None
    except Exception:
        pass
    from .player2 import api_base
    try:
        from .registration import project_game_id
        game = project_game_id(root or Path(__file__).resolve().parents[1])
        if not game:
            return None
        request = Request(api_base() + '/joules', headers={'player2-game-key': game})
        with build_opener(ProxyHandler({})).open(request, timeout=5) as response:
            value = json.loads(response.read(4096)).get('joules')
            return value if _finite_num(value) is not None else None
    except Exception:
        return None
