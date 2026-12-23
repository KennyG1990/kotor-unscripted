"""Summarize recorded bank intentions. A ticket cannot prove actual delivery."""
import re

from kotor_player2.mmo_server import admission


def _describe(ticket):
    unknown = dict(kind='unreadable')
    if not isinstance(ticket, dict):
        return unknown
    key, delta = ticket.get('id'), ticket.get('delta')
    if (not isinstance(key, str) or not re.fullmatch('[a-f0-9]{32}', key)
            or type(delta) is not int or not delta):
        return unknown
    if 'item' in ticket:
        item, index, bag = ticket['item'], ticket.get('index'), ticket.get('bag')
        if (not isinstance(item, dict) or type(item.get('count')) is not int
                or item['count'] != abs(delta) or not isinstance(item.get('resref'), str)
                or not item['resref'].strip() or 'index' not in ticket
                or type(bag) is not int or min(bag, bag + delta) < 0
                or (delta > 0 and (type(index) is not int or index < 0))
                or (delta < 0 and index is not None)
                or any(k in ticket for k in ('bank', 'wallet', 'proposed'))):
            return unknown
        kind = 'item'
    else:
        if (any(k in ticket for k in ('bag', 'index'))
                or any(type(ticket.get(k)) is not int or ticket[k] < 0 for k in ('wallet', 'bank', 'proposed'))
                or ticket['wallet'] + delta < 0 or ticket['bank'] - delta != ticket['proposed']):
            return unknown
        kind = 'credits'
    return dict(kind=kind, direction='withdrawal' if delta > 0 else 'deposit', amount=abs(delta))


def summarize(db, records, decode, *, names=False):
    """Run inside the stopped-world comparison guard. Keep historical copies separate."""
    current, paused, aliases, owners = [], [], {}, {}

    def add(name, profile, target, **extra):
        if (not isinstance(name, str) or not name.isprintable() or not name or name.strip() != name
                or profile.get('name', name) != name or owners.setdefault(admission.folded(name), name) != name):
            raise ValueError('Ambiguous profile')
        if 'bank_pending' in profile:
            alias = aliases.setdefault(name, len(aliases) + 1)
            target.append(dict(character=name if names else f'Character {alias}',
                               **_describe(profile['bank_pending']), **extra))

    for name, raw in db.execute('SELECT name, profile_json FROM players ORDER BY name'):
        if not isinstance(raw, str):
            raise ValueError('Invalid profile')
        add(name, decode(raw), current)
    for path, row in records:
        add(row['profile']['name'], row['profile'], paused, record=path.stem)
    return dict(current=current, paused=paused,
                note='Current entries need review. Paused copies may repeat a current or resolved request. '
                     'Delivery is unknown. Do not retry. No changes were made.')
