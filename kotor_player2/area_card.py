"""What the people of a hub know about it: the area card (GUIDE-2).

The card is built by code from the server's own placements each time someone needs it, so it can only name places
that are really in this zone, with directions from where the speaker stands. The model words what a local says;
this module supplies the facts, and the written lines used when no model answers.
"""
from __future__ import annotations

import math

from . import factions as factions_mod
from . import sandbox as sandbox_mod

COMPASS = ('north', 'northeast', 'east', 'southeast', 'south', 'southwest', 'west', 'northwest')
HOW_FAR = ((5.0, 'a few steps away'), (12.0, 'close by'), (25.0, 'a short walk'), (60.0, 'across the plaza'))

# Who meets new arrivals in each safe hub: a person of that place, unarmed and never hostile.
GREETERS = {
    'tar_m02aa': dict(name='Sergeant Orlen Vasce', title='Upper City patrol sergeant'),
    'tar_m02ae': dict(name='Jassa Renn', title='cantina fixer'),
    'manm26ad': dict(name='Portmaster Tavvik', title='Ahto docking bay liaison'),
    'tat_m17ab': dict(name='Dockrunner Pell', title="Czerka bay quartermaster"),
    'manm26aa': dict(name='Harbor Liaison Tavvik', title='Ahto port liaison'),
    'tat_m17aa': dict(name='Pell Dorrin', title="Czerka quartermaster's runner"),
    '501ond': dict(name='Warden Darell Korr', title='Iziz spaceport customs officer'),
    'danm13': dict(name='Ilsa Varn', title='Enclave landing pad steward'),
    'korr_m33aa': dict(name='Vessk Morra', title='Dreshdae customs clerk'),
    'korr_m35aa': dict(name='Acolyte Draven Mox', title='Academy gate acolyte'),
    'kas_m22aa': dict(name='Officer Lenna Strake', title='Czerka landing port officer'),
    'liv_m99aa': dict(name='Kesh Vorran', title="war-station quartermaster's runner"),
    '402dxn': dict(name='Bren Ordahl', title='camp scout'),
    '301nar': dict(name='Nalo Vretch', title='refugee sector fixer'),
    '201tel': dict(name='Officer Daria Venn', title='Citadel Station dock officer'),
    '101per': dict(name='Gaz Ollin', title='mining docks foreman'),
    '601dan': dict(name='Corwin Hale', title='Khoonda militia sentry'),
}
DEFAULT_GREETER = dict(name='Ennis Drael', title='hub steward')
GREETER_TAG = 'p2legend_hub_greeter'

# What each placed terminal is for, in the words a local would use.
TERMINAL_PURPOSE = {
    'craft_bench': 'crafting, repairs and schematics',
    'kolto_tank': 'healing',
    'ops_board': 'supplies, the vault bank, character services, travel and group work',
    'holodeck_term': 'practice fights with nothing at stake',
    'local_transit': 'transit to the rest of the planet',
    'ebon_board': 'the docking bay; your ship, for travel off-world',
    'job_board': 'paid work: contracts and bounties',
}
HUB_NPC_PURPOSE = {
    'jedi': 'speaks for the Jedi Order; tells recruits how to join',
    'sith': 'speaks for the Sith; tells recruits how to join',
    'bounty': 'hands out bounty contracts',
}
FACTION_ROLE_PURPOSE = {
    'leader': 'leads the {faction} here; the one who takes recruits',
    'officer': 'gives {faction} work',
    'quartermaster': 'keeps the {faction} armory',
    'commander': 'commands the {faction} here',
}
# Roles that never appear on a card: the greeter is the speaker, and secret contacts are not common knowledge.
UNLISTED_ROLES = frozenset({'greeter', 'secret'})


def greeter_for_zone(zone_id: str) -> dict:
    return dict(GREETERS.get(str(zone_id or ''), DEFAULT_GREETER))


def zone_has_greeter(zone) -> bool:
    """Every safe hub on a planet gets a greeter; ships, flashpoints and raids do not."""
    return bool(
        zone is not None
        and getattr(zone, 'is_hub', False)
        and getattr(zone, 'is_safe_zone', False)
        and not sandbox_mod.is_ship_zone(getattr(zone, 'zone_id', ''))
        and getattr(zone, 'kind', '') not in ('flashpoint', 'raid')
    )


def _xy(pos):
    if not isinstance(pos, (list, tuple)) or len(pos) < 2:
        return None
    try:
        x, y = float(pos[0]), float(pos[1])
    except (TypeError, ValueError):
        return None
    return (x, y) if (math.isfinite(x) and math.isfinite(y)) else None


def direction_words(from_pos, to_pos) -> str:
    """Plain directions from one point to another: a compass heading and how far, never coordinates."""
    a, b = _xy(from_pos), _xy(to_pos)
    if a is None or b is None:
        return ''
    dx, dy = b[0] - a[0], b[1] - a[1]
    dist = math.hypot(dx, dy)
    if dist < 2.0:
        return 'right here'
    heading = COMPASS[int(((math.degrees(math.atan2(dx, dy)) % 360.0) + 22.5) // 45.0) % 8]
    far = next((words for most, words in HOW_FAR if dist <= most), 'a fair walk')
    return f'to the {heading}, {far}'


def _place(kind, name, pos, purpose, from_pos):
    return dict(kind=kind, name=str(name), pos=list(pos)[:3] if pos else None, purpose=purpose,
                where=direction_words(from_pos, pos))


def build_area_card(daemon, from_pos=None) -> dict:
    """The facts a local knows: what is placed in this zone and where, the ways out, and the danger nearby."""
    zone = getattr(daemon, 'zone', None)
    zid = str(getattr(zone, 'zone_id', '') or '')
    origin = from_pos if _xy(from_pos) else (getattr(daemon, 'districts', None) or {}).get('hub_plaza')
    places = []
    for role, rec in (getattr(daemon, 'terminals', None) or {}).items():
        purpose = TERMINAL_PURPOSE.get(role)
        if purpose and isinstance(rec, dict) and _xy(rec.get('pos')):
            places.append(_place('terminal', rec.get('name') or role, rec['pos'], purpose, origin))
    broker = getattr(daemon, 'quest_broker', None)
    if isinstance(broker, dict) and _xy(broker.get('pos')):
        places.append(_place('npc', broker.get('name'), broker['pos'], f"{broker.get('title') or 'broker'}; keeps the job board", origin))
    vendor = getattr(daemon, 'zone_consignment_vendor', None)
    if isinstance(vendor, dict) and _xy(vendor.get('pos')):
        places.append(_place('vendor', vendor.get('name') or 'Merchant', vendor['pos'], 'buys, sells and takes consignments', origin))
    for stall in (getattr(daemon, 'zone_player_vendors', None) or {}).values():
        if isinstance(stall, dict) and _xy(stall.get('pos')):
            places.append(_place('vendor', stall.get('name') or 'Bazaar stall', stall['pos'], "a traveller's market stall", origin))
    for rec in (getattr(daemon, 'hub_legends', None) or {}).values():
        if not isinstance(rec, dict) or not _xy(rec.get('pos')):
            continue
        role = str(rec.get('role') or '')
        if role in UNLISTED_ROLES:
            continue
        fid = str(rec.get('faction_id') or '')
        spec = factions_mod.FACTION_BY_ID.get(fid) if fid else None
        if spec is not None:
            tmpl = FACTION_ROLE_PURPOSE.get(role, 'serves the {faction}')
            purpose = tmpl.format(faction=spec.name)
            name = f"{rec.get('name')}, {rec.get('title')}" if rec.get('title') else rec.get('name')
        else:
            purpose = HUB_NPC_PURPOSE.get(role)
            name = rec.get('name')
        if purpose:
            places.append(_place('npc', name, rec['pos'], purpose, origin))

    exits, danger = [], []
    mode = str(getattr(getattr(daemon, 'config', None), 'galaxy_mode', 'k1') or 'k1')
    in_mode = {z.zone_id for z in sandbox_mod.zones_for_galaxy_mode(mode)}
    for z in sandbox_mod.same_planet_zones(zid) if zid else ():
        if z.zone_id == zid or z.zone_id not in in_mode or sandbox_mod.is_ship_zone(z.zone_id):
            continue
        (exits if z.is_safe_zone else danger).append(str(z.label).split(' — ')[-1].split(' - ')[-1])
    return dict(
        zone_id=zid,
        zone_label=str(getattr(zone, 'label', '') or ''),
        planet=str(getattr(zone, 'planet', '') or ''),
        places=places,
        exits=exits,
        danger=danger,
    )


def format_area_card(card: dict, *, max_places: int = 11) -> str:
    """The card as one prompt block. It says plainly that these are the only places to name."""
    if not card or not (card.get('places') or card.get('exits') or card.get('danger')):
        return ''
    bits = []
    for p in (card.get('places') or ())[:max_places]:
        where = f" ({p['where']})" if p.get('where') else ''
        bits.append(f"{p['name']}{where}: {p['purpose']}")
    text = 'AREA (the only places here; directions are from where the listener stands): ' + '; '.join(bits) + '.'
    if card.get('exits'):
        text += ' By transit: ' + ', '.join(card['exits'][:4]) + '.'
    if card.get('danger'):
        text += ' Dangerous nearby: ' + ', '.join(card['danger'][:3]) + '.'
    return text


# The places a newcomer most needs, in the order a local would mention them.
# What a newcomer is pointed to first: gear, trade, a side to join, then the rest (GUIDE-2 acceptance 3).
_NEWCOMER_ORDER = ('crafting', 'buys, sells', 'recruits', 'healing', 'job board', 'transit', 'docking bay')


def newcomer_places(card: dict, count: int = 3) -> list[dict]:
    places = list((card or {}).get('places') or ())

    def rank(p):
        text = str(p.get('purpose') or '')
        return next((i for i, key in enumerate(_NEWCOMER_ORDER) if key in text), len(_NEWCOMER_ORDER))

    return sorted(places, key=rank)[:max(0, int(count))]


def _mention(p: dict) -> str:
    where = p.get('where') or 'right here'
    short = str(p.get('name') or '').split(',')[0]
    return f"the {short} is {where}" if p.get('kind') != 'npc' else f"{short} is {where}"


def fallback_greeting(card: dict, persona: dict, player_name: str) -> str:
    """The greeter's written welcome when no model answers. It still names real places."""
    picks = newcomer_places(card, 2)
    planet = str((card or {}).get('planet') or 'this port')
    if not picks:
        return f"Welcome to {planet}, {player_name}. Keep your credits close."
    names = '; '.join(_mention(p) for p in picks)
    return f"Welcome to {planet}, {player_name}. {names[0].upper()}{names[1:]}."


def fallback_directions(card: dict, player_name: str) -> str:
    """A local's written answer when no model answers: the places most people ask after."""
    picks = newcomer_places(card, 2)
    if not picks:
        return f"Not much here, {player_name}. Try the next district."
    names = '; '.join(_mention(p) for p in picks)
    return f"{names[0].upper()}{names[1:]}."


def ambient_line(card: dict, rng, *, event: str = '') -> str:
    """One overheard remark about a nearby place or a current event, for an overhead bark."""
    if event:
        return event
    places = list((card or {}).get('places') or ())
    if not places:
        return ''
    p = places[rng.randrange(len(places))]
    short = str(p.get('name') or '').split(',')[0]
    where = p.get('where') or 'nearby'
    lines = (
        f"{short}'s {where}, if anyone's asking.",
        f"Busy at the {short} today.",
    )
    return lines[rng.randrange(len(lines))]
