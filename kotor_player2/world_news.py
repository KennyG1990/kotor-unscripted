"""World events reach players as the world, not as banners (GUIDE-4).

A world boss, the krayt, a galaxy event or a fight over territory is news: something happening at a real place.
Players learn of it the way people in the world would: the ground shakes where it is, locals talk about it, and a
contact on the same planet calls. Nobody gets a bracketed banner; admins still see the raw line.

This module is pure logic: what a news item holds, where it is felt, which cues reach a player in a given zone,
and the written fallback words. The daemon side (world_director/world_cues.py) plays the effects, the talk and the
calls. Shards of one server share the news through a small file in the server's state folder, so a hub NPC in
Anchorhead knows the krayt is stirring in the Dune Sea.

Rules kept here:
- cues are local: the ground shakes only in the event's zone and the zones next to it, and only people on the same
  planet hear locals talk of it or get a call; galaxy-wide news (a Star Forge rite, a planet changing hands) is
  talked about everywhere, but shakes nobody far away;
- when several events overlap, the most important one leads (krayt and bosses before territory news);
- talk about an event stops when it ends;
- every cue has written words for when no model answers, and none uses a command name or a UI instruction.
"""
from __future__ import annotations

import re

import json
import os
import time
from pathlib import Path

SHAKE_HEAVY = 6002          # visualeffects.2da VFX_IMP_SCREEN_SHAKE: shaketype 2, 1 s, no model
SHAKE_LIGHT = 6003          # visualeffects.2da VFX_IMP_OVERKILL: shaketype 1
SHAKE_REACH_M = 30.0        # the engine shakes cameras within this distance of the effect
# GUIDE-4 (#269): what a tremor sounds like (`coopsandbox sound`). The krayt's battle cry is a stock creature sound;
# a heavy tremor is close (full loudness), a light one is the next zone over (faint).
ROAR_SOUND = 'c_kraytdrg_bat1'
ROAR_LOUDNESS = {'heavy': 100, 'light': 40}
SOUND_REACH_M = 4.0         # played at the player's feet: the one feeling the tremor hears it, and whoever stands by
SIREN_SOUND = 'mgs_alarm'    # a city's alarm while raiders fight in it (stock in both games)
SIREN_LOUDNESS = {'heavy': 90, 'light': 45}

PRIORITY = {'krayt': 90, 'boss': 80, 'flashpoint': 70, 'galaxy_event': 60, 'rift': 55, 'conquest': 40}
DEFAULT_TTL = {'krayt': 1800.0, 'boss': 1800.0, 'flashpoint': 1200.0, 'galaxy_event': 900.0, 'rift': 900.0,
               'conquest': 900.0}
# Phases in which the ground moves. A boss shakes the ground only where it fights; the krayt as it stirs and rises.
SHAKING = {'krayt': ('stirring', 'open', 'surfaced', 'fighting'), 'boss': ('awake', 'fighting'),
           'flashpoint': ('awake', 'fighting'), 'galaxy_event': ('fighting',), 'rift': ('awake',)}
# Zones that feel an event in a neighbouring zone (the krayt is felt in Anchorhead and at the Sand People enclave).
NEAR_ZONES = {'tat_m18aa': ('tat_m17ab', 'tat_m17aa', 'tat_m17ad', 'tat_m20aa')}
TREMOR_GAP_SEC = (35.0, 75.0)   # between tremors felt by one player, drawn at random
FOOTFALL_HEAVY_M = 45.0          # a boss's footfalls shake hard this close
FOOTFALL_LIGHT_M = 120.0         # and lightly out to here
BARK_GAP_SEC = 75.0              # between two things one local says about events
CALL_PER_EVENT = 1               # calls one player gets about one event
NEWS_FILE = 'world_news.json'
NEWS_MAX = 24


def _zone(zone_id: str):
    from . import sandbox as sandbox_mod
    return sandbox_mod.ZONE_BY_ID.get(str(zone_id or '').strip().lower())


def place_of(zone_id: str) -> str:
    """The place as people say it: no planet prefix, no menu tags such as "Raid:", "(GenoHaradan)" or "(Lv 20)"."""
    zs = _zone(zone_id)
    if zs is None:
        return ''
    name = zs.label.split(' — ')[-1].split(' - ')[-1].strip()
    name = re.sub(r'^(Raid|Flashpoint|Operation|Heroic|Event):\s*', '', name)
    name = re.sub(r'\s*\([^)]*\)', '', name).strip()
    name = re.sub(r'^The\s+', '', name)              # callers say "the {place}"
    return name or zs.label


def planet_of(zone_id: str) -> str:
    zs = _zone(zone_id)
    return zs.planet if zs is not None else ''


def make_item(kind: str, zone_id: str, *, phase: str, what: str, now: float, key: str = '', ttl: float | None = None,
              galaxy_wide: bool = False, name: str = '', pos=None) -> dict:
    """One piece of news: what is happening (facts, not words to say), where, and how far it carries."""
    kind = kind if kind in PRIORITY else 'galaxy_event'
    zid = str(zone_id or '').strip().lower()
    return dict(
        id=str(key or f'{kind}:{zid}'),
        kind=kind,
        zone_id=zid,
        planet=planet_of(zid),
        place=place_of(zid) or zid,
        phase=str(phase or 'active'),
        what=' '.join(str(what or '').split())[:200],
        name=str(name or '')[:64],
        pos=[round(float(v), 1) for v in pos[:3]] if pos else None,
        started=float(now),
        updated=float(now),
        until=float(now) + float(ttl if ttl is not None else DEFAULT_TTL.get(kind, 900.0)),
        galaxy_wide=bool(galaxy_wide),
        priority=PRIORITY.get(kind, 50),
    )


def reach(item: dict, zone_id: str) -> str:
    """How an event reaches someone standing in zone_id: 'here', 'near', 'planet', 'galaxy' or '' (not at all)."""
    zid = str(zone_id or '').strip().lower()
    if not item or not zid:
        return ''
    if zid == item.get('zone_id'):
        return 'here'
    if zid in NEAR_ZONES.get(item.get('zone_id'), ()):
        return 'near'
    if item.get('planet') and planet_of(zid) == item.get('planet'):
        return 'planet'
    return 'galaxy' if item.get('galaxy_wide') else ''


def cues_for(item: dict, zone_id: str) -> set:
    """Which spoken cues reach a player in zone_id: 'talk' (locals) and 'call' (a contact on the same planet)."""
    how = reach(item, zone_id)
    if not how:
        return set()
    return {'talk', 'call'} if how in ('here', 'near', 'planet') else {'talk'}


def _dist2d(a, b):
    try:
        return ((float(a[0]) - float(b[0])) ** 2 + (float(a[1]) - float(b[1])) ** 2) ** 0.5
    except (TypeError, ValueError, IndexError):
        return None


def tremor_for(item: dict, zone_id: str, player_pos=None) -> str:
    """'heavy', 'light' or '' for a player standing at player_pos in zone_id.

    The krayt shakes its whole zone, and the zones next to it lightly. A boss is felt by its footfalls: heavy
    close by, light farther off, nothing beyond, so the ground itself leads a player to it."""
    if not item or item.get('phase') not in SHAKING.get(item.get('kind'), ()):
        return ''
    how = reach(item, zone_id)
    if item.get('kind') == 'krayt':
        return 'heavy' if how == 'here' else ('light' if how == 'near' else '')
    if how != 'here':
        return ''
    d = _dist2d(player_pos, item.get('pos')) if item.get('pos') and player_pos else None
    if d is None:
        return 'light' if item.get('kind') in ('galaxy_event',) else ''
    if d <= FOOTFALL_HEAVY_M:
        return 'heavy'
    return 'light' if d <= FOOTFALL_LIGHT_M else ''


def is_invasion(item: dict) -> bool:
    """An invasion's news (mmo_events posts it as a galaxy event keyed `invasion:...`)."""
    return bool(item) and item.get('kind') == 'galaxy_event' and str(item.get('id') or '').startswith('invasion:')


def sound_for(item: dict, how: str):
    """(resref, loudness percent) heard with a tremor of strength `how` from item, or None.

    The krayt roars. A city under invasion sounds its alarm while the raiders fight: loud close to them, fainter
    farther off, so the sound leads a player to the fight."""
    if not item or how not in ROAR_LOUDNESS:
        return None
    if item.get('kind') == 'krayt':
        return ROAR_SOUND, ROAR_LOUDNESS[how]
    if is_invasion(item) and item.get('phase') == 'fighting':
        return SIREN_SOUND, SIREN_LOUDNESS[how]
    return None


def lead_item(items, zone_id: str):
    """The event that leads talk in zone_id: the most important one that reaches it, the closest if tied."""
    order = {'here': 3, 'near': 2, 'planet': 1, 'galaxy': 0}
    best = [i for i in (items or ()) if reach(i, zone_id)]
    if not best:
        return None
    return max(best, key=lambda i: (i.get('priority', 0), order[reach(i, zone_id)], i.get('updated', 0)))


def talk_fact(item: dict, zone_id: str, from_pos=None) -> str:
    """The facts a local knows, for grounded talk: what, where, and the way there in world terms."""
    from . import area_card as area_mod
    from . import leads as leads_mod
    if not item:
        return ''
    how = reach(item, zone_id)
    if how == 'here':
        where = area_mod.direction_words(from_pos, item.get('pos')) if from_pos and item.get('pos') else ''
        where = f"here, {where} of where you stand" if where and where != 'right here' else 'right here'
    else:
        where = f"at {item.get('place')}" + ('' if how in ('near', 'planet') else f" on {item.get('planet')}")
    way = '' if how == 'here' else leads_mod.route_words(zone_id, item.get('zone_id'))
    return (f"What people are talking about: {item.get('what')} ({where}" + (f"; way there: {way}" if way else '')
            + ').')


BARK_MAX = 72               # an overhead line above a local's head


def fallback_bark(item: dict, zone_id: str, rng=None, *, from_pos=None) -> str:
    """Something a local says when a player walks by, in their own words (used when no model answers)."""
    from . import area_card as area_mod
    k, ph = item.get('kind'), item.get('phase')
    place, name = item.get('place') or 'out there', item.get('name') or 'something big'
    here = reach(item, zone_id) == 'here'
    way = area_mod.direction_words(from_pos, item.get('pos')) if here and from_pos and item.get('pos') else ''
    way = way.split(',')[0] if way and way != 'right here' else ''
    if k == 'boss' and here and way and ph not in END_WORDS:
        lines = (f"{name} was seen {way}. Watch yourself.", f"Stay clear of {name}, {way}.")
        line = lines[int(rng.random() * len(lines)) % len(lines)] if rng is not None else lines[0]
        return clip_bark(line)
    if k == 'krayt':
        if ph in ('stirring', 'open'):
            lines = (f"Feel that? Something huge is moving under the {place}.",
                     f"Sand's been shaking all day. A krayt is waking in the {place}.")
        elif ph in ('surfaced', 'fighting'):
            lines = (f"The krayt's up in the {place}. Hunters are heading out.",
                     f"Krayt broke the surface in the {place}. I'm staying put.")
        elif ph == 'fallen':
            lines = (f"The krayt is dead! Hunters brought it down in the {place}.",)
        else:
            lines = (f"The krayt went back under the {place}. Quiet, for now.",)
    elif k == 'boss':
        if ph == 'fallen':
            lines = (f"{name} is down. Word just came from {place}.",)
        elif here:
            lines = (f"{name} is loose around here. Watch yourself.", f"Stay clear of {name}. It's close.")
        else:
            lines = (f"Heard {name} is loose at {place}.", f"Hunters came back from {place} shaken.")
    elif ph in END_WORDS:
        lines = (f"Things have calmed down at {place}.",)
    else:
        lines = (f"Trouble at {place}, they say.", f"Did you hear what's going on at {place}?")
    if rng is not None and len(lines) > 1:
        line = lines[int(rng.random() * len(lines)) % len(lines)]
    else:
        line = lines[0]
    return clip_bark(line)


END_WORDS = ('fallen', 'gone', 'over', 'withdrawn', 'called_off')


def clip_bark(text: str) -> str:
    s = ' '.join(str(text or '').split())
    if len(s) <= BARK_MAX:
        return s
    cut = s[:BARK_MAX - 1]
    for stop in ('. ', '! ', '? '):
        i = cut.rfind(stop)
        if i >= 20:
            return cut[:i + 1]
    return cut.rsplit(' ', 1)[0].rstrip(',;:') + '.'


def _names_place(text: str, item: dict) -> bool:
    from . import leads as leads_mod
    low = str(text or '').lower()
    keys = leads_mod._key_tokens(item.get('place')) + leads_mod._key_tokens(item.get('planet'))
    return (not keys) or any(k in low for k in keys)


def accept_remark(text: str, item: dict) -> str:
    """A model's remark is used only if it is clean, short and names the place; otherwise ''."""
    from . import leads as leads_mod
    s = leads_mod.plain_text(text)
    if not s or len(s) > BARK_MAX or not leads_mod.is_clean(s) or not _names_place(s, item):
        return ''
    return s


def accept_call(text: str, item: dict, fallback: str, route: str = '', ways=(), here: str = '') -> tuple[str, bool]:
    """(line, used_model): the model's call when it is clean and names the place, else the written fallback."""
    from . import leads as leads_mod
    s = leads_mod.plain_text(text)[:leads_mod.SPOKEN_MAX]
    if (s and leads_mod.is_clean(s) and _names_place(s, item) and leads_mod.route_in_order(s, route)
            and names_the_way(s, route) and says_heading(s, here) and not warns_off(s)
            and not leads_mod.invents_a_way(s, ways)):
        return s, True
    return fallback, False


_HEADINGS = ('northeast', 'northwest', 'southeast', 'southwest', 'north', 'south', 'east', 'west')


def _headings_in(text: str) -> list:
    low = str(text or '').lower().replace('-', ' ')
    for a in ('north', 'south'):
        for b in ('east', 'west'):
            low = low.replace(f'{a} {b}', f'{a}{b}')
    words = low.replace(',', ' ').replace('.', ' ').replace(';', ' ').split()
    return [w for w in words if w in _HEADINGS]


def says_heading(text: str, here: str) -> bool:
    """A call to a player already in the event's zone gives the heading from where they stand, and no other: two
    blind testers in the right zone walked away from the boss after a local had guessed "southward" (2026-12-11)."""
    want = _headings_in(here)
    if not want or here == 'right here':
        return True
    got = _headings_in(text)
    return bool(got) and all(g == want[0] for g in got)


WAY_WORDS = ('transit', 'shuttle', 'speeder', 'ship', 'spaceport')


def names_the_way(text: str, route: str) -> bool:
    """A call about a place elsewhere says how to get there. Blind testers who heard of the krayt but not the way
    walked the hub's edge for 17 turns (2026-12-11); a local had told them, but the call had not."""
    way = str(route or '').lower()
    needed = [w for w in WAY_WORDS if w in way]
    if not way or way == 'right here' or not needed:
        return True
    low = str(text or '').lower()
    return any(w in low for w in needed)


def fallback_call(item: dict, player_name: str, contact: str, route: str, first_step: str = '',
                  here: str = '') -> str:
    """A contact's comlink call about an event in the player's region (used when no model answers). `here` is the
    way from where the player stands when they are already in the event's zone (area_card.direction_words)."""
    take = f" Take {route}." if route and route != 'right here' else ''
    if take and first_step:
        take = f" Take {route}, from {first_step}."
    if here and here != 'right here':
        take = f" You're close: it's {here} from where you stand."
    place = item.get('place')
    if item.get('kind') == 'krayt':
        if item.get('phase') in ('surfaced', 'fighting'):
            return f"{player_name}, {contact} here. The krayt has surfaced in the {place}. Hunters are out.{take}"
        return f"{player_name}, {contact} here. The krayt is stirring under the {place}. Hunters are gathering.{take}"
    if item.get('kind') == 'boss':
        return (f"{player_name}, {contact}. {item.get('name') or 'Something big'} is loose at {place}. Fighters are "
                f"heading out; you could help.{take}")
    return f"{player_name}, {contact}. Word from {place}: {item.get('what')}. They could use you.{take}"


WARN_OFF = ('stay clear', 'stay away', 'keep away', 'avoid', 'low profile', 'stay hidden', 'lie low', 'keep your head down')


def warns_off(text: str) -> bool:
    """A call that tells the player to keep away defeats its purpose: it is there to bring fighters in."""
    low = str(text or '').lower()
    return any(w in low for w in WARN_OFF)


class WorldNews:
    """Active news, shared by the shards of one server through a small file in its state folder."""

    def __init__(self, state_dir=None):
        self.path = Path(state_dir) / NEWS_FILE if state_dir else None
        self.items: dict[str, dict] = {}
        self._mtime = 0.0

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            mt = self.path.stat().st_mtime
        except OSError:
            return
        if mt == self._mtime:
            return
        try:
            raw = json.loads(self.path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return
        if isinstance(raw, dict):
            self.items = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
            self._mtime = mt

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(f'.{os.getpid()}.tmp')
            tmp.write_text(json.dumps(self.items, sort_keys=True), encoding='utf-8')
            os.replace(tmp, self.path)
            self._mtime = self.path.stat().st_mtime
        except OSError:
            pass

    def post(self, item: dict) -> dict:
        """Add an event, or move one already known to its new phase (keeping when it started)."""
        self._load()
        old = self.items.get(item['id'])
        if old:
            item = dict(old, **{k: v for k, v in item.items() if k not in ('started',)})
        self.items[item['id']] = item
        if len(self.items) > NEWS_MAX:
            for k in sorted(self.items, key=lambda k: self.items[k].get('updated', 0))[:len(self.items) - NEWS_MAX]:
                self.items.pop(k, None)
        self._save()
        return item

    def end(self, item_id: str) -> None:
        """The event is over: nobody talks of it any more."""
        self._load()
        if self.items.pop(str(item_id), None) is not None:
            self._save()

    def active(self, now: float | None = None) -> list:
        self._load()
        ts = time.time() if now is None else float(now)
        gone = [k for k, v in self.items.items() if float(v.get('until', 0)) <= ts]
        for k in gone:
            self.items.pop(k, None)
        if gone:
            self._save()
        return list(self.items.values())

    def felt_in(self, zone_id: str, now: float | None = None) -> list:
        return sorted((i for i in self.active(now) if reach(i, zone_id)), key=lambda i: -i.get('priority', 0))
