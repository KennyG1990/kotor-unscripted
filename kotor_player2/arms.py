"""What they fight with, and whether a thing they might learn or hold fits it.

The owner, 2026-11-15: "I don't want to have my companion making dumb choices that don't make sense, speccing into
swords and guns and using neither." A run from level 1 to 20 had shown it: a weapon feat for a pistol and another
for a rifle, and the attacks they actually use never improved. They were choosing blind: nothing told them which
feat goes with which weapon, or what is in their hand.

Everything here is the game's own tables (the engine fork's coopfightfacts: which feats are ways of striking in
close or of shooting, what each feat follows, and for each kind of weapon its focus, specialisation and required
feats) put beside the game's own record of what they hold and carry. The model still chooses. Code only marks
each thing with what it is for, and keeps out a feat for a weapon they do not have: that one is not a choice, it
is a mistake nobody would make with the facts in front of them.
"""
from .build import worn

HANDS = (4, 5)
BODY_SLOT = 1

STYLE_GREAT_WEAPON = 316
STYLE_DUAL_WIELD = 317
STYLE_DUELIST = 318
STYLE_SNAPSHOT = 319
STYLE_DEFENSE = 320
STYLE_EQUILIBRIUM = 321
FIGHTING_STYLES = frozenset((
    STYLE_GREAT_WEAPON, STYLE_DUAL_WIELD, STYLE_DUELIST,
    STYLE_SNAPSHOT, STYLE_DEFENSE, STYLE_EQUILIBRIUM,
))

MASTERY_GREAT_WEAPON = 322
MASTERY_DUAL_WIELD = 323
MASTERY_DEFENSE = 324
MASTERY_EQUILIBRIUM = 325
FIGHTING_MASTERIES = frozenset((
    MASTERY_GREAT_WEAPON, MASTERY_DUAL_WIELD,
    MASTERY_DEFENSE, MASTERY_EQUILIBRIUM,
))
FIGHTING_FEAT_IDS = FIGHTING_STYLES | FIGHTING_MASTERIES

AURA_CONQUEST = 326
AURA_CONVICTION = 327
AURA_HATRED = 328
AURA_PRESENCE = 329
AURA_PROTECTION = 330
AURA_VIGOR = 331
AURA_WARDING = 332
GUARDIAN_AURAS = frozenset((
    AURA_CONQUEST, AURA_CONVICTION, AURA_HATRED,
    AURA_PRESENCE, AURA_PROTECTION, AURA_VIGOR, AURA_WARDING,
))

EMPOWER_DISTANT = 333
EMPOWER_EXTENDED = 334
EMPOWER_HEIGHTENED = 335
EMPOWER_QUICKENED = 336
EMPOWER_TWINNED = 337
EMPOWER_LINGERING = 338
EMPOWER_REFOCUSED = 339
EMPOWER_SEEKING = 340
FORCE_EMPOWER_FEATS = frozenset((
    EMPOWER_DISTANT, EMPOWER_EXTENDED, EMPOWER_HEIGHTENED, EMPOWER_QUICKENED,
    EMPOWER_TWINNED, EMPOWER_LINGERING, EMPOWER_REFOCUSED, EMPOWER_SEEKING,
))

CAPSTONE_MASTER_OF_COMBAT = 341
CAPSTONE_FOE_SLAYER = 342
CAPSTONE_STROKE_OF_LUCK = 343
CAPSTONE_TITANS_POWER = 344
CAPSTONE_BLINDING_AGILITY = 345
CAPSTONE_UNNATURAL_RESILIENCE = 346
CAPSTONE_CUNNING_INTELLECT = 347
CAPSTONE_EXALTED_AWARENESS = 348
CAPSTONE_OVERWHELMING_PRESENCE = 349
CLASS_CAPSTONE_FEATS = frozenset((
    CAPSTONE_MASTER_OF_COMBAT,
    CAPSTONE_FOE_SLAYER,
    CAPSTONE_STROKE_OF_LUCK,
))
ABILITY_CAPSTONE_FEATS = frozenset((
    CAPSTONE_TITANS_POWER,
    CAPSTONE_BLINDING_AGILITY,
    CAPSTONE_UNNATURAL_RESILIENCE,
    CAPSTONE_CUNNING_INTELLECT,
    CAPSTONE_EXALTED_AWARENESS,
    CAPSTONE_OVERWHELMING_PRESENCE,
))

ARMOR_PROF_HEAVY = 4
ARMOR_PROF_LIGHT = 5
ARMOR_PROF_MEDIUM = 6


def tables(facts):
    """The game's tables, indexed: dict(feat={id: row}, kind={base item: row})."""
    facts = facts if isinstance(facts, dict) else {}
    return dict(feat={f['id']: f for f in facts.get('feats') or [] if isinstance(f, dict) and type(f.get('id')) is int},
                kind={k['base']: k for k in facts.get('kinds') or [] if isinstance(k, dict) and type(k.get('base')) is int})


def weapons(gear, t):
    """(what is in their hands, what else they carry that is a weapon), each a list of (item, its kind row)."""
    def kind(item):
        row = t['kind'].get(item.get('baseItem')) if isinstance(item, dict) else None
        return row if row and row.get('weapon') else None
    has = worn(gear or {})
    held = [(has[slot], kind(has[slot])) for slot in HANDS if slot in has and kind(has[slot])]
    carried = [(item, kind(item)) for item in (gear or {}).get('bag') or [] if kind(item)]
    return held, carried


def use_of(feat_id, t, seen=()):
    """'melee', 'ranged' or None for a feat. The game marks only the first step of a line of attacks (Rapid Shot,
    not Improved Rapid Shot); a later step is what the one it follows is."""
    row = t['feat'].get(feat_id) or {}
    if row.get('use') in ('melee', 'ranged'):
        return row['use']
    for before in row.get('after') or []:
        if before not in seen:
            found = use_of(before, t, tuple(seen) + (feat_id,))
            if found:
                return found
    return None


def root_of(feat_id, t):
    """The first step of the line a feat belongs to."""
    seen = set()
    while feat_id not in seen:
        seen.add(feat_id)
        before = (t['feat'].get(feat_id) or {}).get('after') or []
        if not before:
            break
        feat_id = before[0]
    return feat_id


def stance_root(facts, held):
    """The first feat of the line that goes with how they hold their weapons (two, or one), or None."""
    facts = facts if isinstance(facts, dict) else {}
    now = hands_now(facts, held)
    return facts.get('twoWeaponFeat') if now == 'two' else facts.get('duelFeat') if now == 'one' else None


def hands_now(facts, held):
    """How they are fighting by what is in their hands: 'two' (a weapon in each, or a double blade), 'one' (a single
    one-handed weapon and the other hand empty), or None (nothing held, or one weapon that takes both hands)."""
    facts = facts if isinstance(facts, dict) else {}
    if len(held) >= 2 or any(kind.get('wield') == facts.get('doubleWield') for _, kind in held):
        return 'two'
    if len(held) == 1 and held[0][1].get('wield') not in (facts.get('bothHandsWield') or []):
        return 'one'
    return None


def how(row):
    return 'shoots' if row.get('ranged') else 'for striking in close'


def frame(facts, gear, way=None):
    """What their fighting is judged by: dict(ranged={True|False}, bases={base items}, stance='two'|'one'|None, way).
    With a discipline (discipline.py) it is the discipline, whatever is in their hands now, so that they build toward
    it before they find such a weapon; without one, what is in their hands."""
    from . import discipline as disciplines
    t = tables(facts)
    held, _ = weapons(gear, t)
    if way in disciplines.ARMS:
        ranged = way in ('pistol', 'two_pistols', 'rifle', 'heavy')
        bases = {k['base'] for k in t['kind'].values() if k.get('weapon') and disciplines.fits(way, k)}
        stance = disciplines.hands(way)
        return dict(ranged={ranged}, bases=bases, stance=stance, way=way, any=True)
    return dict(ranged={bool(kind.get('ranged')) for _, kind in held}, bases={kind['base'] for _, kind in held},
                stance=hands_now(facts, held), way=None, any=bool(held))


def owned(own):
    return {f.get('id'): f.get('name') for f in (own or {}).get('feats') or [] if isinstance(f, dict)}


def _armor_weight(gear, t):
    """Weight class of body armor in slot 1 ('none', 'light', 'medium', 'heavy')."""
    body = worn(gear or {}).get(BODY_SLOT)
    if not isinstance(body, dict):
        return 'none'
    kind = t['kind'].get(body.get('baseItem')) or {}
    needs = set(kind.get('needs') or ())
    if ARMOR_PROF_HEAVY in needs:
        return 'heavy'
    if ARMOR_PROF_MEDIUM in needs:
        return 'medium'
    if ARMOR_PROF_LIGHT in needs:
        return 'light'
    return 'none'


def _carries_usable_medium_heavy_armor(gear, t, have):
    for item in (gear or {}).get('bag') or []:
        if not isinstance(item, dict) or item.get('cannot'):
            continue
        kind = t['kind'].get(item.get('baseItem')) or {}
        needs = set(kind.get('needs') or ())
        if (ARMOR_PROF_HEAVY in needs and ARMOR_PROF_HEAVY in have) or (
                ARMOR_PROF_MEDIUM in needs and ARMOR_PROF_MEDIUM in have):
            return True
    return False


def _classify_combat4_feat(feat_id, facts, f, held, carried, gear, t, have):
    """(note_or_None, is_wasted) for SW5e Fighting Styles (316..321) and Masteries (322..325)."""
    double_wield = facts.get('doubleWield', 3)
    if feat_id in FIGHTING_STYLES:
        already = [other for other in have if other in FIGHTING_STYLES and other != feat_id]
        if already:
            names = ', '.join(have[o] or f'#{o}' for o in sorted(already))
            return f'you already have a fighting style ({names}); only one style is allowed', True

    if feat_id in (STYLE_GREAT_WEAPON, MASTERY_GREAT_WEAPON):
        if f['way'] == 'double_blade':
            return 'for fighting with a two-handed or double-bladed melee weapon, your discipline', False
        if f['way'] == 'lightsaber':
            has_double_saber = any(kind.get('wield') == double_wield for _, kind in held + carried)
            if has_double_saber:
                return 'for a double-bladed lightsaber in your setup', False
            return 'for two-handed melee weapons, which does not match a single lightsaber', True
        if f['way']:
            return 'for two-handed melee weapons; it is not your discipline', True
        if any((not kind.get('ranged')) and kind.get('wield') == double_wield for _, kind in held):
            return 'for the two-handed melee weapon in your hand', False
        if held or carried:
            return 'for two-handed melee weapons you do not hold', True
        return None, False

    if feat_id in (STYLE_DUAL_WIELD, MASTERY_DUAL_WIELD):
        if f['way']:
            is_melee_two = (False in f['ranged'] and f['stance'] == 'two')
            is_dual_saber = (
                f['way'] == 'lightsaber' and
                (hands_now(facts, held) == 'two' or
                 any(kind.get('wield') == double_wield for _, kind in held + carried)))
            if is_melee_two or is_dual_saber:
                return 'for fighting with two melee weapons, your discipline', False
            return 'for fighting with two melee weapons; it is not your discipline', True
        if held:
            if hands_now(facts, held) == 'two' and any(not kind.get('ranged') for _, kind in held):
                return 'for the two melee weapons you wield', False
            return 'for fighting with two melee weapons, not how you hold your weapons', True
        if carried:
            melee_held_like = [item for item, kind in carried if not kind.get('ranged')]
            has_double = any(kind.get('wield') == double_wield for _, kind in carried if not kind.get('ranged'))
            if has_double or len(melee_held_like) >= 2:
                return 'for fighting with two melee weapons you carry', False
            return 'for fighting with two melee weapons you do not have', True
        return None, False

    if feat_id == STYLE_DUELIST:
        if f['way']:
            fits_single = f['way'] in ('blade', 'pistol') or (
                f['way'] == 'lightsaber' and hands_now(facts, held) != 'two')
            if fits_single:
                return 'for fighting with a single one-handed weapon, your discipline', False
            return 'for fighting with a single one-handed weapon; it is not your discipline', True
        if held:
            if len(held) == 1 and held[0][1].get('wield') in (2, 4):
                return 'for the single weapon in your hand', False
            return 'for fighting with a single one-handed weapon and an empty off-hand', True
        if carried:
            if any(kind.get('wield') in (2, 4) for _, kind in carried):
                return 'for a single one-handed weapon you carry', False
            return 'for a single one-handed weapon you do not have', True
        return None, False

    if feat_id == STYLE_SNAPSHOT:
        if f['way']:
            if True in f['ranged']:
                return 'for close-range blaster shooting, your discipline', False
            return 'for blaster shooting; it is not your discipline', True
        if held:
            if any(kind.get('ranged') for _, kind in held):
                return 'for the blaster in your hand', False
            return 'for blaster weapons you do not hold', True
        if carried:
            if any(kind.get('ranged') for _, kind in carried):
                return 'for a blaster weapon you carry', False
            return 'for blaster weapons you do not have', True
        return None, False

    if feat_id in (STYLE_DEFENSE, MASTERY_DEFENSE):
        weight = _armor_weight(gear, t)
        if weight in ('medium', 'heavy') or _carries_usable_medium_heavy_armor(gear, t, have):
            return 'for medium or heavy armor defense', False
        return 'requires medium or heavy armor, and you wear light or no armor', True

    if feat_id in (STYLE_EQUILIBRIUM, MASTERY_EQUILIBRIUM):
        weight = _armor_weight(gear, t)
        if weight in ('none', 'light'):
            return 'for light or unarmored mobility and defense', False
        return 'requires light or no armor; incompatible with your medium/heavy armor', True

    return None, False


def feat_notes(options, facts, own, gear, way=None):
    """({feat id: what it is for, in a few words}, the ids that are for a weapon they do not have) for the feats
    offered at a level. With no weapon at all, held or carried, and no discipline, nothing is kept out. With a
    discipline, what fits it is open and what does not is closed, whatever they hold now."""
    from . import discipline as disciplines
    facts = facts if isinstance(facts, dict) else {}
    t = tables(facts)
    held, carried = weapons(gear, t)
    have = owned(own)
    notes, wasted = {}, set()
    f = frame(facts, gear, way)
    for candidate in ((options or {}).get('feats') or {}).get('candidates') or []:
        feat_id = candidate.get('id')
        row = t['feat'].get(feat_id) or {}
        parts = []
        before = [have[b] for b in row.get('after') or [] if have.get(b)]
        if before:
            parts.append('the next step of ' + ' and '.join(before) + ', which you have')
        if feat_id in FIGHTING_FEAT_IDS:
            style_note, style_bad = _classify_combat4_feat(feat_id, facts, f, held, carried, gear, t, have)
            if style_note:
                parts.append(style_note)
            if style_bad:
                wasted.add(feat_id)
            if parts:
                notes[feat_id] = '; '.join(parts)
            continue
        focus = [k for k in t['kind'].values() if k.get('weapon') and feat_id in (k.get('focus'), k.get('spec'))]
        needs = [k for k in t['kind'].values() if k.get('weapon') and feat_id in (k.get('needs') or [])]
        kinds = focus or needs
        worn_kinds = [k for k in t['kind'].values() if not k.get('weapon') and feat_id in (k.get('needs') or [])]
        if worn_kinds and not kinds:
            # Training to wear a kind of thing (seen with Player2 answering, 2026-11-15: heavy armour training taken
            # by one who had no heavy armour). Kept out unless they wear or carry such a thing.
            bases = {k['base'] for k in worn_kinds}
            theirs = [i for i in list(worn(gear or {}).values()) + list((gear or {}).get('bag') or [])
                      if isinstance(i, dict) and i.get('baseItem') in bases]
            if theirs:
                parts.append(f"lets you wear the {theirs[0]['name']} you have")
            else:
                parts.append('lets you wear a kind of thing you do not have')
                if held or carried:
                    wasted.add(feat_id)
        if kinds and f['way']:
            # Their discipline decides: training for its weapons is open, for any other closed.
            if {k['base'] for k in kinds} & f['bases']:
                parts.append('for ' + disciplines.WORDS[f['way']] + ', your discipline')
            else:
                parts.append('for a kind of weapon that is not your discipline')
                wasted.add(feat_id)
        elif kinds:
            bases = {k['base'] for k in kinds}
            in_hand = [item for item, kind in held if kind['base'] in bases]
            in_pack = [item for item, kind in carried if kind['base'] in bases]
            if in_hand:
                parts.append(f"for the {in_hand[0]['name']} in your hand")
            elif in_pack:
                parts.append(f"for the {in_pack[0]['name']} you carry but do not hold")
                if focus and held:
                    wasted.add(feat_id)     # sharpening a weapon they are not using, with another in their hand
            else:
                parts.append('for a kind of weapon you do not have')
                if held or carried:
                    wasted.add(feat_id)
        elif root_of(feat_id, t) in (facts.get('twoWeaponFeat'), facts.get('duelFeat')) and facts.get('twoWeaponFeat'):
            # Seen with Player2 answering on the free model, 2026-11-15: Two-Weapon Fighting taken twice by one
            # holding a single pistol.
            two = root_of(feat_id, t) == facts.get('twoWeaponFeat')
            now = f['stance']
            said = 'for fighting with a weapon in each hand' if two else 'for fighting with a single weapon and the other hand empty'
            if now == ('two' if two else 'one'):
                said += ', which is how you fight'
            elif held or f['way']:
                said += '; that is not how you hold your weapons'
                wasted.add(feat_id)
            parts.append(said)
        elif use_of(feat_id, t):
            ranged = use_of(feat_id, t) == 'ranged'
            said = 'a way of shooting' if ranged else 'a way of striking in close'
            if f['way'] and ranged not in f['ranged']:
                said += '; it is not your discipline'
                wasted.add(feat_id)
            elif f['way']:
                said += ', which is your discipline'
            elif any(bool(kind.get('ranged')) == ranged for _, kind in held) or (not ranged and not held):
                said += ', which suits what is in your hand' if held else ', which suits bare hands'
            elif any(bool(kind.get('ranged')) == ranged for _, kind in carried):
                said += '; you carry a weapon for it but do not hold it'
                if held:
                    # Seen with Player2 answering, 2026-11-15: a pistol in their hand, a blade in the pack, and
                    # Power Attack taken at level 3. Marked, it was taken all the same; now it is not to be had
                    # until the blade is what they hold.
                    wasted.add(feat_id)
            else:
                said += '; you have no weapon it works with'
                if held or carried:
                    wasted.add(feat_id)
            others = sorted(name for other, name in have.items() if other != feat_id and other not in (row.get('after') or [])
                            and use_of(other, t) == use_of(feat_id, t))
            if others and not before:
                # A second line beside the one they have (seen with Player2 answering, 2026-11-15: Power Blast
                # taken at level 17 with Rapid Shot, the attack they use, still at its first step).
                said += ('; it is another way beside ' + ' and '.join(others) + ', which you have: only one is used at a time, '
                         'and taking the one you have further makes it stronger')
                if any(use_of(c.get('id'), t) == use_of(feat_id, t) and any(have.get(b) for b in (t['feat'].get(c.get('id')) or {}).get('after') or [])
                       for c in options['feats']['candidates']):
                    wasted.add(feat_id)     # while a further step of the one they have is on offer, a second line is not
            parts.append(said)
        if parts:
            notes[feat_id] = '; '.join(parts)
    return notes, wasted


STRENGTH, DEXTERITY = 0, 1   # the game's numbers for them


def ability_notes(facts, gear):
    """({ability id: what it does for how they fight}, the ids that do nothing for it). By the game's rules strength
    adds to striking in close and nothing to shooting. Seen with Player2 answering on the free model, 2026-11-15:
    a point put into strength by one who fights with a pistol."""
    t = tables(facts)
    held, _ = weapons(gear, t)
    if held and all(kind.get('ranged') for _, kind in held):
        return {STRENGTH: 'adds to striking in close; you fight by shooting, so it does nothing for how you fight'}, {STRENGTH}
    if held and not any(kind.get('ranged') for _, kind in held):
        # Seen with Player2 answering on the free model, 2026-11-15: a blade in hand, and every point into dexterity.
        return {STRENGTH: 'your aim and the harm you do with the weapon in your hand',
                DEXTERITY: 'how hard you are to hit; it adds nothing to your aim or harm with a blade'}, set()
    return {}, set()


FIGHT_EVERY = 6     # levels: by each of these they have put at least one more feat into how they fight


def behind(options, facts, own, gear, way=None):
    """Whether they have fallen behind in how they fight: fewer feats for it than one for every FIGHT_EVERY levels,
    with something for it on offer now. Seen with Player2 answering on the free model, 2026-11-15: twenty levels
    and not one further step of the attack in their hand. When they are behind, this level's feat is chosen from
    those that are for fighting."""
    choice = preferred(options, facts, own, gear, way)
    if not choice:
        return False
    t = tables(facts)
    f = frame(facts, gear, way)
    ranged, bases = f['ranged'], f['bases']
    put = 0
    stance = root_for(facts, f['stance'])
    for feat_id in owned(own):
        row = t['feat'].get(feat_id) or {}
        use = use_of(feat_id, t)
        if feat_id in FIGHTING_FEAT_IDS:
            put += 1
        elif use and (use == 'ranged') in ranged and row.get('after'):
            put += 1          # a further step of an attack that goes with their hand
        elif any(feat_id in (t['kind'][b].get('focus'), t['kind'][b].get('spec')) for b in bases):
            put += 1
        elif stance is not None and root_of(feat_id, t) == stance:
            put += 1          # fighting with one weapon, or with two, as they do (seen with Player2 answering on
                              # Haiku, 2026-11-15: two duelling feats counted for nothing, and the third was refused)
    level = (options or {}).get('level')
    return type(level) is int and put < level // FIGHT_EVERY


def root_for(facts, stance):
    facts = facts if isinstance(facts, dict) else {}
    return facts.get('twoWeaponFeat') if stance == 'two' else facts.get('duelFeat') if stance == 'one' else None


def preferred(options, facts, own, gear, way=None):
    """The feats that most plainly go with how they fight, best first: a further step of an attack they have that
    goes with what is in their hand, then the focus or specialisation for the weapon in their hand. Used only to
    fill a place they left empty or asked for something that cannot be taken."""
    t = tables(facts)
    have = owned(own)
    held, carried = weapons(gear, t)
    f = frame(facts, gear, way)
    if not f['any']:
        return []
    ranged, bases = f['ranged'], f['bases']
    steps, focus, stance, styles = [], [], [], []
    root = root_for(facts, f['stance'])
    for candidate in ((options or {}).get('feats') or {}).get('candidates') or []:
        feat_id = candidate.get('id')
        row = t['feat'].get(feat_id) or {}
        if feat_id in FIGHTING_FEAT_IDS:
            _, style_bad = _classify_combat4_feat(feat_id, facts, f, held, carried, gear, t, have)
            if not style_bad:
                styles.append(feat_id)
            continue
        use = use_of(feat_id, t)
        if use and (use == 'ranged') in ranged and any(have.get(b) for b in row.get('after') or []):
            steps.append(feat_id)
        elif any(feat_id in (t['kind'][b].get('focus'), t['kind'][b].get('spec')) for b in bases):
            focus.append(feat_id)
        elif root is not None and root_of(feat_id, t) == root:
            stance.append(feat_id)
    return steps + focus + stance + styles


def fight_now(facts, own, gear, used=(), due=False):
    """'HOW YOU FIGHT NOW': what is in their hands, what else they carry to fight with, which of their trained
    attacks go with it, and what they used in their last fights. '' when the game's tables are not to be had."""
    t = tables(facts)
    if not t['kind'] and not t['feat']:
        return ''
    held, carried = weapons(gear, t)
    lines = ['HOW YOU FIGHT NOW (the game\'s own record)']
    lines.append('  In your hands: ' + (', '.join(f"{item['name']} ({how(kind)})" for item, kind in held) if held else 'nothing'))
    if carried:
        lines.append('  You also carry: ' + ', '.join(f"{item['name']} ({how(kind)})" for item, kind in carried[:5]))
    attacks = []
    for feat_id, name in owned(own).items():
        use = use_of(feat_id, t)
        if use in ('melee', 'ranged'):
            ranged = use == 'ranged'
            fits = any(bool(kind.get('ranged')) == ranged for _, kind in held) or (not ranged and not held)
            attacks.append(f"{name} ({'shooting' if ranged else 'in close'}; " + ('goes with what you hold' if fits else 'does not go with what you hold') + ')')
    if attacks:
        lines.append('  Your trained attacks: ' + ', '.join(attacks))
    if used:
        lines.append('  ' + ' '.join(used[-3:]))
    if due:
        lines.append('  You have put little into how you fight, and your partner fights beside you every day. This time the '
                     'feat is for that: choose among the ones not marked CANNOT BE TAKEN NOW.')
    lines.append('  A feat marked as for a weapon you do not have, or for one you carry while another is in your hand, cannot be '
                 'taken now. Get better at what you fight with; if you mean to fight another way, change what you hold first. '
                 'One trained attack taken further serves better than several left at their first step.')
    return '\n'.join(lines)


def gear_notes(facts, own, gear):
    """{item template: what it is for and what training they have for it} for the weapons they hold or carry."""
    t = tables(facts)
    have = owned(own)
    held, carried = weapons(gear, t)
    notes = {}
    for item, kind in held + carried:
        parts = [how(kind)]
        trained = [have[f] for f in (kind.get('focus'), kind.get('spec')) if have.get(f)]
        if trained:
            parts.append('you have ' + ' and '.join(trained))
        attacks = [name for feat_id, name in have.items() if use_of(feat_id, t) == ('ranged' if kind.get('ranged') else 'melee')]
        parts.append('your trained attacks that go with it: ' + (', '.join(sorted(attacks)) if attacks else 'none'))
        notes[str(item.get('tpl')).lower()] = '; '.join(parts)
    return notes


def to_hand(facts, own, gear, way=None):
    """With nothing in their main hand and a weapon they can use in their pack, the one their training goes with:
    (template, name), or None. Seen with Player2 answering on the free model, 2026-11-15: handed a short sword and a
    stun baton, they kept both in the pack and fought with bare hands. A weapon they can use and do not hold is not
    a choice anyone would make with the facts in front of them."""
    from .build import wearable
    has = worn(gear or {})
    if 4 in has:
        return None
    t = tables(facts)
    have = owned(own)
    fits = [item for item in wearable(gear or {}) if 4 in (item.get('slots') or []) and not item.get('cannot')]
    if not fits:
        return None

    def trained(item):
        kind = t['kind'].get(item.get('baseItem')) or {}
        if not kind.get('weapon'):
            return -1
        score = sum(2 for f in (kind.get('focus'), kind.get('spec')) if have.get(f))
        score += sum(1 for feat_id in have if use_of(feat_id, t) == ('ranged' if kind.get('ranged') else 'melee'))
        return score

    if way:
        from . import discipline as disciplines
        theirs = [item for item in fits if disciplines.fits(way, t['kind'].get(item.get('baseItem')))]
        if theirs:
            fits = theirs          # a weapon of their discipline first
    best = max(fits, key=trained)
    if t['kind'] and trained(best) < 0:
        return None
    return best['tpl'], best['name']


def to_discipline(facts, own, gear, way):
    """With a weapon in their main hand that is not of their discipline, and one that is in the pack: that one,
    (template, name), or None. Seen with Player2 answering on Haiku, 2026-11-15: a blade discipline, and a rifle in
    hand from the pack's pistol, rifle and two swords."""
    from . import discipline as disciplines
    from .build import wearable
    if way not in disciplines.ARMS:
        return None
    t = tables(facts)
    hand = worn(gear or {}).get(4)
    if not hand or disciplines.fits(way, t['kind'].get(hand.get('baseItem'))):
        return None
    theirs = [item for item in wearable(gear or {}) if 4 in (item.get('slots') or []) and not item.get('cannot')
              and disciplines.fits(way, t['kind'].get(item.get('baseItem')))]
    return (theirs[0]['tpl'], theirs[0]['name']) if theirs else None
