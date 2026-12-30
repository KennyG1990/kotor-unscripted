"""Safe-hub player-initiated parting ways and Past Companions Gallery (F8).

Decided 2026-11-23:
- Companions never leave the party on their own.
- Inside safe hubs only (the Ebon Hawk `ebo_m12aa` or cantina modules, out of combat while connected),
  the player may choose `[Part ways here]` on the conversation screen, confirm via a second step,
  reclaim loaned gear (`cooptakeback`), archive the retired companion's spoiler-safe biography and
  journal to `past-gallery.json`, clear the host's guest seat (`coopforgetguest`), and recruit a new
  companion on the same save.
"""
import json
from pathlib import Path
import time

from . import compiler
from . import epilogue
from . import jedi
from .life import journal as life_journal
from .persona import bond_seen
from .profile import side
from .record import planet_of
from .talk import BACK, LEAVE

SAFE_HUB_MODULES = frozenset({
    'ebo_m12aa',   # Ebon Hawk interior
    'tar_m02ab',   # Taris Upper City Cantina
    'tar_m03ab',   # Taris Lower City (Javyar's) Cantina
    'tat_m17ab',   # Tatooine Anchorhead Hunting Lodge
    'tat_m17ae',   # Tatooine Anchorhead Cantina
    'manm26ab',    # Manaan Ahto West Mercenary Enclave / Cantina
    'korr_m33ab',  # Korriban Dreshdae Cantina
})

GALLERY_FILE = 'past-gallery.json'
GALLERY_KEPT = 24

PART_LABEL = '[Part ways here]'
PART_SAID = 'This is where our paths part. Let us say goodbye here.'
CONFIRM_LABEL = '[Yes, part ways here]'
CONFIRM_SAID = 'Take care of yourself out there. Goodbye.'

FAREWELL_SCHEMA = dict(
    type='object',
    additionalProperties=False,
    required=['farewell'],
    properties=dict(
        farewell=dict(type='string', maxLength=260),
    ),
)


def is_safe_hub(module, area_name='', *, fighting=False, connected=True):
    """True only when connected, out of combat, and standing aboard the Ebon Hawk or in a cantina."""
    if not connected or fighting:
        return False
    mod = str(module or '').strip().lower()
    if mod in SAFE_HUB_MODULES:
        return True
    area = str(area_name or '').strip().lower()
    return bool(area) and ('cantina' in area or 'hunting lodge' in area)


def can_part_ways(profile, context, place=None):
    """Whether `[Part ways here]` may be offered right now."""
    if not isinstance(profile, dict) or not profile.get('sheet'):
        return False
    ctx = context if isinstance(context, dict) else {}
    spot = place if isinstance(place, dict) else {}
    module = ctx.get('module') or spot.get('module') or ''
    area_name = spot.get('areaName') or ctx.get('area_name') or ''
    return is_safe_hub(
        module,
        area_name,
        fighting=bool(ctx.get('fighting')),
        connected=bool(ctx.get('connected')),
    )


def confirm_exchange(name, player_tag='', hold=60):
    """Confirmation screen before parting ways permanently on this journey (3 rows, well inside 7-row cap)."""
    who = str(name or 'your companion').strip() or 'your companion'
    line = (
        f'(Part ways with {who} here? They will hand back what you lent them, '
        f'step out of your party for good on this journey, and leave their seat open for someone new.)'
    )
    wire = [
        dict(label=CONFIRM_LABEL, line=CONFIRM_SAID, end=True),
        dict(label=BACK, line=BACK),
        dict(label=LEAVE, line=LEAVE, end=True),
    ]
    rows = [
        dict(kind='retire_confirm'),
        dict(kind='back'),
        dict(kind='leave'),
    ]
    return dict(line=line, playerTag=player_tag or '', hold=int(hold), read=2, mouth=0.1, options=wire), rows


def loaned_items_to_return(profile, gear):
    """Items net-handed to the companion by the player (`passed` ledger) that they currently wear or carry.

    Returns `[dict(tpl, name)]` in transfer order (worn items first, then bag items).
    """
    owed = {}
    for entry in (profile or {}).get('passed') or ():
        if not isinstance(entry, dict):
            continue
        what = ' '.join(str(entry.get('what') or '').split()).strip().lower()
        if not what or int(entry.get('credits') or 0) > 0:
            continue
        way = entry.get('way')
        how = entry.get('how')
        if way == 'to_them' and how == 'handed':
            owed[what] = owed.get(what, 0) + 1
        elif way == 'to_partner' and what in owed:
            owed[what] = max(0, owed[what] - 1)
    owed = {k: v for k, v in owed.items() if v > 0}
    if not owed or not isinstance(gear, dict):
        return []

    candidates = []
    for slot_entry in gear.get('slots') or ():
        if not isinstance(slot_entry, dict):
            continue
        item = slot_entry.get('item')
        if isinstance(item, dict) and item.get('tpl'):
            candidates.append(dict(
                tpl=str(item['tpl']).strip(),
                name=' '.join(str(item.get('name') or item['tpl']).split()) or str(item['tpl']),
                stack=1,
            ))
    for item in gear.get('bag') or ():
        if isinstance(item, dict) and item.get('tpl'):
            stack = item.get('stack')
            count = stack if type(stack) is int and stack > 0 else 1
            candidates.append(dict(
                tpl=str(item['tpl']).strip(),
                name=' '.join(str(item.get('name') or item['tpl']).split()) or str(item['tpl']),
                stack=count,
            ))

    to_return = []
    for cand in candidates:
        tpl_key = cand['tpl'].lower()
        name_key = cand['name'].lower()
        for _ in range(cand['stack']):
            matched = name_key if owed.get(name_key, 0) > 0 else (tpl_key if owed.get(tpl_key, 0) > 0 else None)
            if not matched:
                break
            owed[matched] -= 1
            to_return.append(dict(tpl=cand['tpl'], name=cand['name']))
    return to_return


def farewell_messages(brief, name, partner='', place_name=''):
    """Prompt packet (`SPEC-912` Stage 2) for a 1-2 sentence parting line."""
    who = partner or 'your travelling partner'
    where = place_name or 'here'
    packet = compiler.Packet('companion_part_ways', budget=compiler.allowance('companion_part_ways'))
    packet.add(
        'rules',
        'PARTING WAYS\n'
        f'- {who} has decided that the two of you are parting ways at {where}.\n'
        '- Say your parting words in one or two sentences, in your own voice, matching how things actually stand '
        'between you (warm if close, dry or clipped if strained).\n'
        '- Never mention games, players, seats, saves, or rules.\n\n',
    )
    packet.add('briefing', str(brief or '').rstrip() + '\n\n')
    packet.add(
        'format',
        'REPLY FORMAT\n'
        'Return JSON: {"farewell": "<one or two sentences spoken aloud to your partner>"}.',
    )
    system = packet.render()
    messages = [
        dict(role='system', content=system),
        dict(role='user', content=f'{who} says: "{CONFIRM_SAID}"'),
    ]
    return messages, packet.trace()


def check_farewell(value):
    if not isinstance(value, dict) or not isinstance(value.get('farewell'), str):
        raise ValueError('No farewell line given.')
    line = ' '.join(value['farewell'].split())[:260].strip()
    if not line:
        raise ValueError('Empty farewell line.')
    return line


def fallback_farewell(profile, partner='', place_name=''):
    """In-character fallback farewell when Player2 is offline or scripted."""
    bond = (profile or {}).get('bond') if isinstance((profile or {}).get('bond'), dict) else {}
    trust = int(bond.get('trust') if type(bond.get('trust')) is int else 25)
    regard = int(bond.get('regard') if type(bond.get('regard')) is int else 50)
    who = str(partner or '').strip()
    addr = f', {who}' if who else ''
    if trust < 20 or regard < 30:
        return f'Fair enough{addr}. Watch your own back from here on out.'
    if trust >= 60 or regard >= 65:
        return f'It was a good road{addr}. Keep yourself in one piece out there.'
    return f'Clear skies{addr}. Watch yourself out there.'


def _class_summary(profile, own_sheet):
    classes = (own_sheet or {}).get('classes') if isinstance(own_sheet, dict) else None
    if isinstance(classes, list) and classes:
        parts = []
        total = 0
        for entry in classes:
            if not isinstance(entry, dict):
                continue
            cname = str(entry.get('name') or entry.get('class') or '').strip()
            lvl = entry.get('level')
            if cname and type(lvl) is int and lvl > 0:
                parts.append(f'{cname} {lvl}')
                total += lvl
        if parts:
            return ' / '.join(parts), max(1, total)
    actual = (profile or {}).get('actual_build') or {}
    cls_name = str(actual.get('class_name') or ((profile or {}).get('build') or {}).get('class_name') or 'scout').strip()
    lvl = actual.get('level') if type(actual.get('level')) is int and actual.get('level') > 0 else 1
    return f'{cls_name.title()} {lvl}', lvl


def _place_label(place, context):
    spot = place if isinstance(place, dict) else {}
    ctx = context if isinstance(context, dict) else {}
    mod = str(spot.get('module') or ctx.get('module') or '').strip()
    if mod.lower() == 'ebo_m12aa':
        return mod, 'the Ebon Hawk'
    area = ' '.join(str(spot.get('areaName') or '').split())
    planet = planet_of(mod)
    label = ' on '.join(x for x in (area, planet) if x) or mod or 'a safe port'
    return mod, label


def build_gallery_entry(profile, *, own_sheet=None, place=None, context=None, farewell='', returned_items=(), epilogue_data=None):
    """Build a spoiler-free Past Companions Gallery entry.

    Strictly omits hidden state (`_jedi_roll`, `life.hidden`, unrevealed `thread` pieces, raw `inner` buffer).
    """
    sheet = (profile or {}).get('sheet') or {}
    ident = sheet.get('identity') or {}
    hist = sheet.get('history') or {}
    build = (profile or {}).get('build') or {}
    classes_str, level = _class_summary(profile, own_sheet)
    mod, where = _place_label(place, context)

    align = (profile or {}).get('alignment')
    align_view = None
    if isinstance(align, dict) and type(align.get('value')) is int:
        align_view = dict(
            value=align['value'],
            side=side(align['value']),
            why=' '.join(str(align.get('why') or '').split())[:200],
        )

    bond = (profile or {}).get('bond') if isinstance((profile or {}).get('bond'), dict) else {}
    bond_view = dict(
        trust=int(bond.get('trust') if type(bond.get('trust')) is int else 25),
        regard=int(bond.get('regard') if type(bond.get('regard')) is int else 50),
        words=bond_seen(bond),
    )

    diary_entries = [
        dict(
            n=entry.get('n') or idx,
            title=' '.join(str(entry.get('title') or '').split())[:80],
            place=' '.join(str(entry.get('place') or '').split())[:80],
            entry=' '.join(str(entry.get('entry') or '').split())[:700],
        )
        for idx, entry in enumerate((profile or {}).get('diary') or (), 1)
        if isinstance(entry, dict) and str(entry.get('entry') or '').strip()
    ]

    jstate = (profile or {}).get('jedi') if isinstance((profile or {}).get('jedi'), dict) else {}
    became_jedi = jedi.companion_has_jedi_class(own_sheet) or jstate.get('status') in ('awakened', 'jedi')

    partner_name = str(
        (((context or {}).get('leader') or {}).get('name'))
        or ((place or {}).get('player'))
        or 'their partner'
    ).strip() or 'their partner'
    if isinstance(epilogue_data, dict) and epilogue_data.get('paragraphs'):
        ep_data = epilogue_data
    else:
        ep_facts = epilogue.journey_facts(profile, own_sheet=own_sheet, partner=partner_name)
        ep_data = epilogue.fallback_epilogue(ep_facts)
    ep_paras = [str(p).strip()[:340] for p in (ep_data.get('paragraphs') or ())[:3] if str(p).strip()]
    ep_headline = ' '.join(str(ep_data.get('headline') or '').split())[:120]

    return dict(
        name=str((profile or {}).get('name') or ident.get('name') or 'Companion')[:20],
        age=ident.get('age') if type(ident.get('age')) is int else None,
        gender=str(build.get('gender') or '')[:16],
        homeworld=' '.join(str(ident.get('homeworld') or '').split())[:40],
        occupation=' '.join(str(ident.get('occupation') or '').split())[:80],
        appearance=' '.join(str(ident.get('appearance') or '').split())[:220],
        voice=' '.join(str(ident.get('voice') or '').split())[:240],
        voice_tts_id=str((((profile or {}).get('voice_tts') or {}).get('id')) or (profile or {}).get('voice_id') or '')[:80],
        summary=' '.join(str(hist.get('summary') or '').split())[:500],
        classes=classes_str,
        level=level,
        jedi=bool(became_jedi),
        alignment=align_view,
        bond=bond_view,
        parted_at=dict(
            module=mod[:40],
            place=where[:80],
            played_seconds=round(float((profile or {}).get('played') or 0.0), 1),
            timestamp=time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()),
        ),
        farewell=' '.join(str(farewell or '').split())[:260],
        epilogue_headline=ep_headline,
        epilogue_paragraphs=ep_paras,
        epilogue_summary=' '.join(ep_paras[:2])[:420],
        returned_items=[str(x)[:64] for x in (returned_items or ()) if str(x).strip()],
        diary=diary_entries[-12:],
        life_told=life_journal(profile) if isinstance((profile or {}).get('life'), dict) else [],
    )


def load_gallery(folder):
    """Read archived companions from `past-gallery.json` (`[]` when none yet)."""
    if not folder:
        return []
    path = Path(folder) / GALLERY_FILE
    if path.is_symlink() or not path.is_file():
        return []
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return []
    return [entry for entry in data if isinstance(entry, dict) and entry.get('name')] if isinstance(data, list) else []


def archive_companion(folder, profile, *, own_sheet=None, place=None, context=None, farewell='', returned_items=(), epilogue_data=None):
    """Append a retired companion to `past-gallery.json` atomically and return the saved entry."""
    entry = build_gallery_entry(
        profile,
        own_sheet=own_sheet,
        place=place,
        context=context,
        farewell=farewell,
        returned_items=returned_items,
        epilogue_data=epilogue_data,
    )
    if not folder:
        return entry
    root = Path(folder)
    root.mkdir(parents=True, exist_ok=True)
    path = root / GALLERY_FILE
    tmp = path.with_suffix('.tmp')
    if path.is_symlink() or tmp.is_symlink():
        raise ValueError('Linked gallery refused.')
    kept = (load_gallery(root) + [entry])[-GALLERY_KEPT:]
    tmp.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + '\n', encoding='utf-8')
    tmp.replace(path)
    return entry


def parted_summary(name, returned_items=()):
    """Human-readable status line after parting ways."""
    who = str(name or 'Your companion').strip()
    returned = [str(x) for x in (returned_items or ()) if str(x).strip()]
    back = (' Returned: ' + ', '.join(returned) + '.') if returned else ''
    return f'You and {who} parted ways here.{back} Their seat is open for someone new.'


def rename_archived(path, tag='retired'):
    """Collision-safe archive rename (`<stem>-<tag>-<timestamp><suffix>`), never deleting existing files."""
    target_path = Path(path)
    if not target_path.exists():
        return None
    stamp = time.strftime('%Y%m%dT%H%M%S')
    cand = target_path.with_name(f'{target_path.stem}-{tag}-{stamp}{target_path.suffix}')
    seq = 2
    while cand.exists():
        cand = target_path.with_name(f'{target_path.stem}-{tag}-{stamp}-{seq}{target_path.suffix}')
        seq += 1
    target_path.rename(cand)
    return cand
