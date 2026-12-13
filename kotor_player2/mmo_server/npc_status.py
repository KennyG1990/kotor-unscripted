"""Build detached NPC rows for one area's operator status display."""


def _actors(nearby, legends, boss, camps, patrols):
    for group, role in ((nearby, 'Creature'), (legends, 'Hub Legend')):
        for actor in group:
            kind = str(actor.get('type') or '').lower()
            if role == 'Creature' and kind and kind != 'creature':
                continue
            yield actor.get('id'), role, actor

    if boss and boss.get('id') is not None:
        yield boss['id'], 'World Boss', dict(
            name=boss.get('name') or 'World Boss', tpl=boss.get('tpl'),
            maxhp=boss.get('maxhp'), pos=boss.get('anchor'))

    for camp in camps:
        name = str(camp.get('name') or 'Camp')
        for actor_id, mob in (camp.get('mobs') or {}).items():
            if isinstance(mob, dict):
                data = dict(name=mob.get('name') or mob.get('tpl'), tpl=mob.get('tpl'),
                            hp=mob.get('hp'), maxhp=mob.get('maxhp'), pos=mob.get('pos'))
            else:
                data = dict(name=name, pos=camp.get('anchor'))
            yield actor_id, f'Camp: {name}', data

    for patrol in patrols:
        if patrol.get('mob_id') is not None:
            yield patrol['mob_id'], 'Patrol', dict(
                name=patrol.get('name') or patrol.get('tpl') or 'Patrol',
                tpl=patrol.get('tpl'), pos=patrol.get('anchor'))


def _row(actor_id, role, data, previous):
    # Later sources refine the role. A missing or zero count in those
    # summaries keeps the value already observed by the engine.
    tag, template = data.get('tag'), data.get('tpl')
    pos = data.get('pos')
    return dict(
        id=actor_id,
        name=str(data.get('name') or tag or previous.get('name') or template or f'NPC #{actor_id}'),
        tag=str(tag or previous.get('tag') or ''),
        tpl=str(template or previous.get('tpl') or ''),
        role=role,
        hp=int(data.get('hp') or 0) or previous.get('hp', 0),
        maxhp=int(data.get('maxhp') or 0) or previous.get('maxhp', 0),
        dead=bool(data.get('dead') or previous.get('dead')),
        pos=list(pos if pos is not None else previous.get('pos') or [0.0, 0.0, 0.0]),
    )


def collect(*, clients, nearby, legends, boss, camps, patrols):
    guests = {int((client.get('guest') or {}).get('id') or 0) for client in clients}
    rows = {}
    for raw_id, role, data in _actors(nearby, legends, boss, camps, patrols):
        try:
            actor_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        if actor_id > 0 and actor_id not in guests:
            rows[actor_id] = _row(actor_id, role, data, rows.get(actor_id, {}))
    return [rows[key] for key in sorted(rows)]
