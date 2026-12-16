"""The companion's build: turning what it wants at a new level into a choice the game accepts.

The model says what it would like; this code makes it legal. It works from the options the
engine reports (points, costs, caps, how many feats, which are candidates) and never offers
the host anything outside them. The host still checks the result against the game's own rules.
"""
import re

ABILITIES = ('Strength', 'Dexterity', 'Constitution', 'Intelligence', 'Wisdom', 'Charisma')
SKILL_NAMES = dict(computeruse='Computer Use', demolitions='Demolitions', stealth='Stealth', awareness='Awareness',
                   persuade='Persuade', repair='Repair', security='Security', treatinjury='Treat Injury')


def parse_choice(text):
    """'c1|a-1|s0:1,5:2|f12|p' as dict(clazz, ability, skills {id: ranks}, feats [ids], powers [ids])."""
    match = re.fullmatch(r'c(-?\d+)\|a(-?\d+)\|s([\d:,]*)\|f([\d,]*)\|p([\d,]*)', text or '')
    if not match:
        raise ValueError('Not a level-up choice: ' + str(text)[:60])
    skills = {}
    for part in filter(None, match.group(3).split(',')):
        skill, _, ranks = part.partition(':')
        skills[int(skill)] = int(ranks)
    return dict(clazz=int(match.group(1)), ability=int(match.group(2)), skills=skills,
                feats=[int(x) for x in match.group(4).split(',') if x],
                powers=[int(x) for x in match.group(5).split(',') if x])


def format_choice(clazz, ability, skills, feats, powers):
    return ('c%d|a%d|s%s|f%s|p%s' % (clazz, ability, ','.join(f'{k}:{v}' for k, v in sorted(skills.items()) if v > 0),
                                      ','.join(str(f) for f in feats), ','.join(str(p) for p in powers)))


def legal_level_choice(options, picked=None):
    """(choice text for the host, summary for people) from the engine's options and the companion's picks.

    picked: dict(ability, skills [{id, ranks}], feats [ids], powers [ids]) as the model returned it, or
    None to take the game's Recommended picks. Anything not allowed is dropped; anything left
    unspent is spent the way the game recommends, so no point or pick is wasted.
    """
    recommended = parse_choice(options['recommended'])
    wanted = picked if isinstance(picked, dict) else {}
    used_theirs = False

    ability = -1
    if options['ability']['due']:
        ask = wanted.get('ability')
        closed = set(options.get('ability_barred') or ())
        if type(ask) is int and 0 <= ask <= 5 and ask not in closed:
            ability, used_theirs = ask, True
        else:
            fallback = [a for a in [recommended['ability']] + [s['id'] for s in sorted(options['ability']['scores'], key=lambda s: -s['score'])]
                        if type(a) is int and 0 <= a <= 5 and a not in closed]
            ability = fallback[0] if fallback else (recommended['ability'] if 0 <= recommended['ability'] <= 5 else 0)

    by_id = {s['id']: s for s in options['skills']['list']}
    points = int(options['skills']['points'])
    ranks = {}

    def raise_skill(skill_id):
        nonlocal points
        skill = by_id.get(skill_id)
        if not skill:
            return False
        if skill['cost'] > points or skill['rank'] + ranks.get(skill_id, 0) + 1 > skill['cap']:
            return False
        points -= skill['cost']
        ranks[skill_id] = ranks.get(skill_id, 0) + 1
        return True

    asked = [(entry['id'], entry['ranks']) for entry in wanted.get('skills') or []
             if isinstance(entry, dict) and type(entry.get('id')) is int and type(entry.get('ranks')) is int and entry['id'] in by_id]
    # "ranks" is how many they add. Seen on the free model over a run from level 1 to 20, 2026-11-15: it often gave
    # the rank it meant to END at instead (awareness 9 for one more rank on 8), for every skill it had. Read as ranks
    # to add, the first skill named swallowed every point. Where the numbers cannot be ranks to add (they cost more
    # than there is to spend) and can be ranks to end at (none is below what they have), they are read as that.
    if (sum(max(0, ranks_) * by_id[skill_id]['cost'] for skill_id, ranks_ in asked) > points
            and all(ranks_ >= by_id[skill_id]['rank'] for skill_id, ranks_ in asked)
            and any(ranks_ > by_id[skill_id]['rank'] for skill_id, ranks_ in asked)):
        asked = [(skill_id, ranks_ - by_id[skill_id]['rank']) for skill_id, ranks_ in asked]
    asked = [(skill_id, min(ranks_, 10)) for skill_id, ranks_ in asked if ranks_ > 0]
    trimmed = False
    for skill_id, count in asked:
        for _ in range(count):
            if raise_skill(skill_id):
                used_theirs = True
            else:
                trimmed = True
    # What is left over goes first to what they are already practised in (the skills of their trade they have most
    # of, a rank each in turn), so that it follows the person the record shows; only then the way the game
    # recommends. (It used to go to the cheapest skill there is: the same run ended with Computer Use at its cap
    # and their own trade half learned.)
    trade = [s['id'] for s in sorted(by_id.values(), key=lambda s: (-s['rank'], s['id'])) if s['rank'] > 0 and s['cost'] == 1]
    again = bool(asked)
    while again:
        again = False
        for skill_id in trade:
            again = raise_skill(skill_id) or again
    for skill_id, count in recommended['skills'].items():
        for _ in range(count):
            raise_skill(skill_id)
    for skill in sorted(by_id.values(), key=lambda s: (s['cost'], s['id'])):
        while raise_skill(skill['id']):
            pass

    # Feats for a weapon they do not have (arms.feat_notes, from the game's own tables): not taken, whoever asks.
    from .arms import FIGHTING_STYLES, GUARDIAN_AURAS, FORCE_EMPOWER_FEATS, ABILITY_CAPSTONE_FEATS
    wasted = set(options.get('wasted') or ()) if isinstance(options.get('wasted'), (list, tuple, set)) else set()
    skip_feats = wasted | FORCE_EMPOWER_FEATS

    ab_block = options.get('ability') if isinstance(options.get('ability'), dict) else {}
    unlocks_map = ab_block.get('unlocksFeats') if isinstance(ab_block.get('unlocksFeats'), dict) else {}
    ab_choices_map = ab_block.get('featChoices') if isinstance(ab_block.get('featChoices'), dict) else {}
    extra_feats = []
    if ability >= 0:
        raw_extra = unlocks_map.get(str(ability))
        if raw_extra is None:
            raw_extra = unlocks_map.get(ability)
        if isinstance(raw_extra, list):
            extra_feats = [c for c in raw_extra if isinstance(c, dict) and 'id' in c]
    seen_feat_ids = {c['id'] for c in options['feats']['candidates']}
    effective_feat_candidates = list(options['feats']['candidates']) + [
        c for c in extra_feats if c['id'] not in seen_feat_ids
    ]
    raw_ab_count = None
    if ability >= 0:
        raw_ab_count = ab_choices_map.get(str(ability))
        if raw_ab_count is None:
            raw_ab_count = ab_choices_map.get(ability)
    effective_feat_count = int(raw_ab_count) if raw_ab_count is not None else int(options['feats']['choices'])
    base_choices = int(options['feats'].get('baseChoices', effective_feat_count))
    lvl = int(options.get('level') or 0)
    has_capstone_bonus = (
        lvl >= 38
        and effective_feat_count > base_choices
        and any(c['id'] in ABILITY_CAPSTONE_FEATS for c in effective_feat_candidates)
    )

    def _feat_blocked(pick, chosen):
        if pick in FIGHTING_STYLES and any(c in FIGHTING_STYLES for c in chosen):
            return True
        if pick in GUARDIAN_AURAS and any(c in GUARDIAN_AURAS for c in chosen):
            return True
        if has_capstone_bonus and pick not in ABILITY_CAPSTONE_FEATS:
            if sum(1 for c in chosen if c not in ABILITY_CAPSTONE_FEATS) >= base_choices:
                return True
        if pick in ABILITY_CAPSTONE_FEATS:
            raw_cap_limit = options['feats'].get('abilityCapstoneLimit')
            if raw_cap_limit is not None:
                cap_limit = max(0, int(raw_cap_limit))
            else:
                cap_limit = 2 if lvl >= 45 else (1 if lvl >= 38 else 0)
            if sum(1 for c in chosen if c in ABILITY_CAPSTONE_FEATS) >= cap_limit:
                return True
        return False

    def take(kind):
        nonlocal used_theirs, trimmed
        candidates = effective_feat_candidates if kind == 'feats' else options[kind]['candidates']
        allowed = [c['id'] for c in candidates]
        count = effective_feat_count if kind == 'feats' else int(options[kind]['choices'])
        chosen = []
        for pick in wanted.get(kind) or []:
            if type(pick) is int and pick in allowed and pick not in chosen and len(chosen) < count:
                if kind == 'feats' and (pick in skip_feats or _feat_blocked(pick, chosen)):
                    trimmed = True
                    continue
                chosen.append(pick)
                used_theirs = True
        prefer = [p for p in options.get('prefer') or [] if type(p) is int] if kind == 'feats' and (trimmed or wasted) else []
        fill = prefer + recommended[kind] + allowed
        pass_skip = skip_feats if kind == 'feats' else wasted
        for pick in [p for p in fill if p not in pass_skip] + (fill if kind == 'feats' else []):
            if len(chosen) >= count:
                break
            if kind == 'feats' and _feat_blocked(pick, chosen):
                continue
            if pick in allowed and pick not in chosen:
                chosen.append(pick)
        return chosen

    feats, powers = take('feats'), take('powers')
    names = {
        'feats': {c['id']: c.get('name') or f'#{c["id"]}' for c in effective_feat_candidates},
        'powers': {c['id']: c.get('name') or f'#{c["id"]}' for c in options['powers']['candidates']},
    }
    summary = dict(
        level=options['level'], theirs=used_theirs, trimmed=trimmed,
        ability=ABILITIES[ability] if ability >= 0 else None,
        skills={SKILL_NAMES.get(by_id[k]['name'], by_id[k]['name']): v for k, v in sorted(ranks.items())},
        feats=[names['feats'][f] for f in feats], powers=[names['powers'][p] for p in powers])
    return format_choice(options['class'], ability, ranks, feats, powers), summary


def level_line(summary):
    """'Level 3: Power Attack; Repair +1, Awareness +1.' for the panel and the record."""
    parts = []
    if summary['ability']:
        parts.append(summary['ability'] + ' +1')
    parts += summary['feats'] + summary['powers']
    if summary['skills']:
        parts.append(', '.join(f'{name} +{count}' for name, count in summary['skills'].items()))
    return f"Level {summary['level']}: " + ('; '.join(parts) if parts else 'nothing to choose') + '.'


def modifier(score):
    """What the game adds for an ability score."""
    return (int(score) - 10) // 2


def level_request(options, short=160):
    """The options as the model reads them: what there is to choose from, and the limits."""
    skills = options['skills']
    lines = [f"You are a new {options['className']}: this is what you start with." if options['level'] == 1 else
             f"You are becoming level {options['level']} ({options['className']})."]
    if options['ability']['due']:
        # The fact a player knows and they did not: in the same run four of five points went on odd scores, which
        # change nothing until the next one.
        lines.append('ABILITY: raise one by 1, by id. What an ability adds to everything that rests on it is its modifier, '
                     'and that rises only when the score reaches an even number.')
        said = options.get('ability_notes') if isinstance(options.get('ability_notes'), dict) else {}
        closed = set(options.get('ability_barred') or ())
        unlocks_map = options['ability'].get('unlocksFeats') if isinstance(options['ability'].get('unlocksFeats'), dict) else {}
        def _unlock_note(ab_id, next_score):
            raw = unlocks_map.get(str(ab_id))
            if raw is None:
                raw = unlocks_map.get(ab_id)
            if not isinstance(raw, list) or not raw:
                return ''
            names_str = ', '.join(f"id {c['id']} {c.get('name') or 'unnamed'}" for c in raw if isinstance(c, dict) and 'id' in c)
            return f" (raising to {next_score} unlocks feat: {names_str})" if names_str else ''
        lines += [f"  id {a['id']} {a['name']}: {a['score']} (modifier {modifier(a['score']):+d}); one more makes "
                  f"{a['score'] + 1} (modifier {modifier(a['score'] + 1):+d})"
                  + _unlock_note(a['id'], a['score'] + 1)
                  + (f" [{said[a['id']]}]" if said.get(a['id']) else '')
                  + (' [CANNOT BE TAKEN NOW]' if a['id'] in closed else '') for a in options['ability']['scores']]
    else:
        lines.append('ABILITY: none this level; answer null.')
    lines.append(f"SKILLS: {skills['points']} point(s) to spend. For each skill you raise, \"ranks\" is how many ranks you ADD "
                 'now (1 or 2, say), never the rank you end at. Leave out a skill you do not raise.')
    for s in skills['list']:
        room = max(0, min(s['cap'] - s['rank'], skills['points'] // max(1, s['cost'])))
        lines.append(f"  id {s['id']} {SKILL_NAMES.get(s['name'], s['name'])}: you have {s['rank']}; "
                     + (f"{s['cost']} point a rank" if s['cost'] == 1 else f"{s['cost']} points a rank"
                        + ('' if s.get('classSkill', True) else ' (not a skill of your trade, so it comes dearer)'))
                     + (f"; you may add up to {room}" if room else '; you cannot add to it now'))
    from .arms import FORCE_EMPOWER_FEATS
    ab_scores = options['ability'].get('scores') or []
    ab_name_by_id = {a['id']: a.get('name', f"ability {a['id']}")
                     for a in ab_scores if isinstance(a, dict) and 'id' in a}
    ab_due = bool(options['ability'].get('due'))
    raw_ab_fc = (options['ability'].get('featChoices')
                 if ab_due and isinstance(options['ability'].get('featChoices'), dict) else {})
    raw_ab_uf = (options['ability'].get('unlocksFeats')
                 if ab_due and isinstance(options['ability'].get('unlocksFeats'), dict) else {})
    for kind, label in (('feats', 'FEATS'), ('powers', 'FORCE POWERS')):
        count = options[kind]['choices']
        if kind != 'feats':
            if not count:
                lines.append(f'{label}: none this level; answer an empty list.')
                continue
            lines.append(f'{label}: choose {count} by id.')
            lines += [f"  id {c['id']} {c.get('name') or 'unnamed'}: {gist(c.get('description'), short)}"
                      for c in options[kind]['candidates']]
            continue
        ab_boosts = []
        for raw_ab, post_cnt in raw_ab_fc.items():
            try:
                ab_id = int(raw_ab)
                post_i = int(post_cnt)
            except (TypeError, ValueError):
                continue
            if post_i > count:
                ab_boosts.append((ab_id, ab_name_by_id.get(ab_id, f'ability {ab_id}'), post_i))
        ab_boosts.sort(key=lambda t: t[0])
        seen_cand_ids = {c['id'] for c in options['feats']['candidates']}
        extra_by_id = {}
        for raw_ab, raw_list in sorted(
            raw_ab_uf.items(),
            key=lambda kv: int(kv[0]) if str(kv[0]).lstrip('-').isdigit() else 999,
        ):
            try:
                ab_id = int(raw_ab)
            except (TypeError, ValueError):
                continue
            if not isinstance(raw_list, list):
                continue
            ab_label = ab_name_by_id.get(ab_id, f'ability {ab_id}')
            for c in raw_list:
                if not isinstance(c, dict) or 'id' not in c or c['id'] in seen_cand_ids:
                    continue
                entry = extra_by_id.setdefault(c['id'], [c, []])
                if ab_label not in entry[1]:
                    entry[1].append(ab_label)
        if not count and not ab_boosts and not extra_by_id:
            lines.append(f'{label}: none this level; answer an empty list.')
            continue
        notes = options.get('notes') if isinstance(options.get('notes'), dict) else {}
        barred = set(options.get('wasted') or ()) | FORCE_EMPOWER_FEATS
        if not count:
            boost_str = ', '.join(
                f"raising id {aid} {aname} gives {pc} choice(s)" for aid, aname, pc in ab_boosts)
            lines.append(
                f'{label}: none by default (answer an empty list unless raising an ability that unlocks a feat); {boost_str}.'
                if boost_str else f'{label}: unlocked only if raising a qualifying ability.')
        elif ab_boosts:
            boost_str = ', '.join(
                f"or {pc} if raising id {aid} {aname}" for aid, aname, pc in ab_boosts)
            lines.append(f'{label}: choose {count} by id ({boost_str}).')
        else:
            lines.append(f'{label}: choose {count} by id.')
        for c in options['feats']['candidates']:
            lines.append(
                f"  id {c['id']} {c.get('name') or 'unnamed'}: {gist(c.get('description'), short)}"
                + (f" [{notes[c['id']]}]" if notes.get(c['id']) else '')
                + (' [CANNOT BE TAKEN NOW]' if c['id'] in barred else ''))
        for c, ab_labels in extra_by_id.values():
            lines.append(
                f"  id {c['id']} {c.get('name') or 'unnamed'}: {gist(c.get('description'), short)}"
                + f" [available if raising {', '.join(ab_labels)}]"
                + (f" [{notes[c['id']]}]" if notes.get(c['id']) else '')
                + (' [CANNOT BE TAKEN NOW]' if c['id'] in barred else ''))
    if options.get('fight_now'):
        lines.append(options['fight_now'])
    return '\n'.join(lines)


# ---- Equipment: what they carry, what they wear, and changes the game allows

SLOT_NAMES = {0: 'head', 1: 'body', 3: 'hands', 4: 'main hand', 5: 'off hand', 7: 'left arm', 8: 'right arm',
              9: 'implant', 10: 'belt'}
# Body and main hand first: what may go in the off hand depends on the main hand.
SLOT_ORDER = (1, 4, 5, 0, 3, 7, 8, 9, 10)


def worn(gear):
    """{slot: item} for what they have on."""
    return {s['slot']: s['item'] for s in gear.get('slots', []) if s.get('item')}


def wearable(gear):
    """The carried items that can go somewhere, one per kind, in the order the model is shown them (from 1)."""
    seen, out = set(), []
    for item in gear.get('bag', []):
        if item.get('slots') and item['tpl'] not in seen:
            seen.add(item['tpl'])
            out.append(item)
    return out


def gear_stamp(gear):
    """Changes when what they could wear or do wear changes; using up a medpac does not change it."""
    return (tuple(sorted(i['tpl'] for i in wearable(gear))),
            tuple(sorted((slot, item['tpl']) for slot, item in worn(gear).items())))


def gear_request(gear, short=200):
    """Their equipment as the model reads it."""
    has = worn(gear)
    lines = ['WHAT YOU HAVE ON']
    for slot in SLOT_ORDER:
        item = has.get(slot)
        lines.append(f"  slot {slot} {SLOT_NAMES[slot]}: " + (
            f"{item['name']} - {' '.join((item.get('description') or '').split())[:short]}" if item else 'nothing'))
    lines.append('WHAT YOU CARRY AND COULD PUT ON')
    notes = gear.get('notes') if isinstance(gear.get('notes'), dict) else {}
    for number, item in enumerate(wearable(gear), 1):
        fits = ', '.join(f'{s} {SLOT_NAMES[s]}' for s in item['slots'] if s in SLOT_NAMES)
        note = notes.get(str(item.get('tpl')).lower())
        lines.append(f"  item {number} {item['name']} (fits slot {fits}): "
                     f"{' '.join((item.get('description') or '').split())[:short]}" + (f' [{note}]' if note else ''))
    held = [f"{has[slot]['name']}: {notes[str(has[slot].get('tpl')).lower()]}" for slot in (4, 5)
            if slot in has and notes.get(str(has[slot].get('tpl')).lower())]
    if held:
        lines.append('WHAT IS IN YOUR HANDS, AND YOUR TRAINING FOR IT')
        lines += ['  ' + line for line in held]
    cannot = [i for i in gear.get('bag', []) if not i.get('slots') and i.get('cannot')]
    if cannot:
        lines.append('WHAT YOU CARRY BUT CANNOT USE')
        lines += [f"  {i['name']}: {i['cannot']}" for i in cannot]
    return '\n'.join(lines)


def legal_gear_changes(gear, picked):
    """[dict(slot, tpl, name)] from the model's picks: only carried items, only where the game lets them go.
    picked: dict(changes=[{slot, item}]) where item is the number shown to the model, or 0 to take off
    what is there. tpl None means take off. The host still judges each change."""
    items, has = wearable(gear), worn(gear)
    out, used = [], set()
    for change in (picked or {}).get('changes') or []:
        if not isinstance(change, dict) or type(change.get('slot')) is not int or type(change.get('item')) is not int:
            continue
        slot, number = change['slot'], change['item']
        if slot not in SLOT_NAMES or slot in used:
            continue
        if number == 0:
            # Nobody is left without clothes, and there is nothing to take off an empty slot.
            if slot != 1 and slot in has:
                used.add(slot)
                out.append(dict(slot=slot, tpl=None, name=has[slot]['name']))
            continue
        if not 1 <= number <= len(items):
            continue
        item = items[number - 1]
        if slot not in item['slots'] or (slot in has and has[slot]['tpl'] == item['tpl']):
            continue
        if any(c['tpl'] == item['tpl'] for c in out) and item.get('stack', 1) < 2 and \
                sum(1 for i in gear.get('bag', []) if i['tpl'] == item['tpl']) < 2:
            continue  # one item cannot be in two places
        used.add(slot)
        out.append(dict(slot=slot, tpl=item['tpl'], name=item['name']))
    return sorted(out, key=lambda c: SLOT_ORDER.index(c['slot']))[:5]


def plain_gear_changes(gear):
    """Without a mind to ask: put something on where there is nothing (clothes, a weapon). Never swaps."""
    has, out = worn(gear), []
    for slot in (1, 4):
        if slot not in has:
            item = next((i for i in wearable(gear) if slot in i['slots']), None)
            if item:
                out.append(dict(slot=slot, tpl=item['tpl'], name=item['name']))
    return out


def gear_line(done):
    """'Blaster Pistol in main hand; took off Combat Suit.' for the panel and the record."""
    return '; '.join((f"{c['name']} in {SLOT_NAMES[c['slot']]}" if c['tpl'] else f"took off {c['name']}") for c in done) + '.'


# ---- Themselves: what the game's own record says they are and can do

SELF_RULE = ('"WHAT YOU ARE AND CAN DO" is the game\'s own record of you, and all of it is fact. Speak, choose and act '
             'by it. A question such as "can you do this?" is a question about YOU, not about whether the thing is in '
             'front of you: the first words of your reply say whether you have the training for it, from this record '
             '(that you do, that you have a little, or that you have none). Only after that may you add that you '
             'cannot see it yet or would want a look. Do not deny or play down training you have, '
             'and do not claim a skill, training or power that is not there. Do not make up something that stops you '
             '(a missing tool, a weakness, an old injury) when neither this record nor what you observe shows it. '
             'When a door or container has "locked": true and your Security is 0, you cannot unlock, pick, pry or '
             'force it open (interact will only rattle a locked handle): say plainly that it is locked and you have no '
             'training with locks, and use keep. '
             'How you feel about what you can do is yours; what you can do is not changed by talk.')


def trained_in(own):
    """The feats and powers they hold, by id. A new one may change how they want to be armed."""
    if not own:
        return ()
    return (tuple(sorted(f['id'] for f in own.get('feats', []))), tuple(sorted(p['id'] for p in own.get('powers', []))))


def gist(text, short):
    """What a feat or power does, from the game's own description. The game opens these with a short
    block of its own (what the feat requires) and then a blank line; that block is passed over,
    whatever language it is in, so the room goes to what the thing does."""
    parts = [' '.join(part.split()) for part in re.split(r'\n\s*\n', text or '') if part.strip()]
    if len(parts) > 1 and len(parts[0]) <= 80:
        parts.pop(0)
    return ' '.join(parts)[:short]


def can_do(own, gear=None, short=110):
    """Their own sheet as the model reads it: the engine's coopsheet, and coopgear for what they have on.
    Every line is the game's; nothing is judged here."""
    if not own:
        return ''
    level = int(own.get('level') or 0)
    classes = ' and '.join(f"level {c['level']} {c['name']}" for c in own.get('classes', []) if c.get('name'))
    lines = ['WHAT YOU ARE AND CAN DO', f"You are a {classes or 'level ' + str(level)}."]
    lines.append('ABILITIES (10 is an ordinary person): ' +
                 ', '.join(f"{a['name'].capitalize()} {a['score']}" for a in own.get('abilities', [])))
    lines.append(f'SKILLS, as ranks of training. 0 is no training at all; {level + 3} is the most anyone of your '
                 'experience can have.')
    for skill in own.get('skills', []):
        rank, value = int(skill.get('rank') or 0), int(skill.get('value') or 0)
        if rank:
            # At the game's cap for their level, that is said in words: a bare number reads as middling.
            note = ', as trained as anyone of your experience can be' if rank >= level + 3 else ''
            note += f' (counts as {value} with your abilities and what you have on)' if value != rank else ''
        else:
            note = '' if skill.get('untrained', True) else ' (cannot be attempted without training)'
        lines.append(f"  {SKILL_NAMES.get(skill['name'], skill['name'])}: {rank}{note}")
    for key, label in (('feats', 'TRAINING YOU HAVE'), ('powers', 'FORCE POWERS YOU HAVE')):
        held = [e for e in own.get(key, []) if e.get('name')]
        if not held:
            lines.append(label + ': none.')
            continue
        lines.append(label)
        lines += [f"  {e['name']}: {gist(e.get('description'), short)}" for e in held]
    if gear:
        has = worn(gear)
        lines.append('WHAT YOU HAVE ON: ' + '; '.join(
            f"{SLOT_NAMES[slot]} {has[slot]['name'] + (' (id ' + has[slot]['tpl'] + ')' if has[slot].get('tpl') else '') if slot in has else 'nothing'}"
            for slot in SLOT_ORDER if slot in has or slot in (4, 5)))
        packed = carried_line(gear)
        if packed:
            lines.append(packed)
    if own.get('stealthed'):
        lines.append('STEALTH: you are currently cloaked in stealth mode.')
    return '\n'.join(lines)


USES = dict(heal='heals', attack='is thrown', guard='shields or steadies you')
# What every reply is told about what they wear. Seen on the free model in a hidden game, 2026-11-15: handed heavy
# armour they have no training for and told to put it on, they said "Got it, I'll suit up now", and nothing happened:
# they were not shown what they carry, and a reply cannot put anything on.
GEAR_RULE = ('- What you carry is under "WHAT YOU CARRY", with what each thing is good for; it is the game\'s own record. You '
             'cannot put anything on or take it off in the middle of an answer: you see to what you wear yourself, straight '
             'after, if you choose to. So never say it is done. Say what you mean to do, or that you will not, and never '
             'agree to wear what the record says you cannot. To give your partner a thing you carry or have on, use the '
             'intent hand_back with its id; what you have on comes off as you hand it over.\n')
HANDED_SECONDS = 180   # after being handed a thing, what their partner says next is put to them when they look it over


def looked_over(done_line, gear, handed=None):
    """What they are told came of looking over what they carry because their partner spoke of it, or None when there
    is nothing to put right: what they changed, or that the thing just handed to them is one they cannot wear. Seen
    with Player2 answering, 2026-11-15: told every time of all they could not wear, they said again after each later
    line that they still could not wear the armour."""
    cannot = [f"{i['name']} ({i['cannot']})" for i in (gear or {}).get('bag') or [] if isinstance(i, dict) and i.get('cannot')
              and i.get('name') and str(i.get('tpl') or '').lower() == str(handed or '').lower()]
    if not done_line and not cannot:
        return None
    return ('looked over what you carry, as your partner spoke of it, and ' +
            ('changed what you wear: ' + done_line if done_line else 'changed nothing.') +
            (' What they just gave you, you cannot wear: ' + '; '.join(cannot[:1]) + '.' if cannot else ''))


def carried_line(gear, most=10):
    """'WHAT YOU CARRY: Battle Armor (you cannot wear it: needs training ...); Blaster Pistol (can go in your main
    hand); Medpac x2 (heals)', from the game's own gear report, or '' when they carry nothing."""
    seen, parts = {}, []
    for item in (gear or {}).get('bag') or []:
        if not isinstance(item, dict) or not item.get('name'):
            continue
        entry = seen.get(item.get('tpl'))
        if entry:
            entry['count'] += item['stack'] if type(item.get('stack')) is int and item['stack'] > 0 else 1
            continue
        if item.get('cannot'):
            note = 'you cannot wear it: ' + item['cannot']
        elif item.get('slots'):
            note = 'can go on your ' + ' or '.join(SLOT_NAMES.get(slot, 'body') for slot in item['slots'][:2])
        else:
            note = USES.get(item.get('use'), '')
        note = (f"id {item['tpl']}" if item.get('tpl') else '') + ('; ' + note if note and item.get('tpl') else note)
        entry = seen[item.get('tpl')] = dict(name=item['name'], count=item['stack'] if type(item.get('stack')) is int and item['stack'] > 0 else 1, note=note)
        parts.append(entry)
    if not parts:
        return ''
    return 'WHAT YOU CARRY: ' + '; '.join(e['name'] + (f" x{e['count']}" if e['count'] > 1 else '') + (f" ({e['note']})" if e['note'] else '')
                                         for e in parts[:most]) + ('; and more' if len(parts) > most else '')
