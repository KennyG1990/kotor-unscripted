"""Inspect saved vault fields without repairing, defaulting or discarding them."""
import re


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def valid_item(row):
    if not isinstance(row, dict) or not _text(row.get('resref')):
        return False
    # Older saves omit the count for a single item.
    count = row.get('count', 1)
    meta = row.get('metadata', {})
    if type(count) is not int or count < 1 or not isinstance(meta, dict):
        return False
    if not meta:
        return True
    kind = meta.get('craft_kind')
    if kind == 'essence':
        return _text(meta.get('essence_id'))
    if kind == 'schematic':
        return _text(meta.get('blueprint_id'))
    if kind == 'subcomponent':
        sub = meta.get('subcomponent')
        return count == 1 and isinstance(sub, dict) and _text(sub.get('sub_id'))
    if kind != 'forged':
        return False
    craft = meta.get('craft_id')
    spec = meta.get('forge_spec')
    if (count != 1 or not _text(craft) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,24}', craft)
            or not isinstance(spec, dict) or spec.get('craft_id') != craft
            or not _text(spec.get('resref')) or spec['resref'].lower() != row['resref'].lower()):
        return False
    props = spec.get('props', [])
    return (type(spec.get('durability')) is int and 0 <= spec['durability'] <= 100
            and type(spec.get('flags', 0)) is int and isinstance(props, list)
            and all(isinstance(prop, dict) for prop in props))


def single_return(row):
    return valid_item(row) and row.get('count', 1) == 1


def readable(player):
    """An existing reservation has separate identity and settlement checks."""
    credits = player.get('bank_credits', 0)
    items = player.get('bank_items', [])
    return (type(credits) is int and credits >= 0 and isinstance(items, list)
            and all(valid_item(item) for item in items))
