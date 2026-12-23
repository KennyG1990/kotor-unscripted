"""Inspect saved vault fields without repairing, defaulting or discarding them."""
import re


def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _label(value):
    if not isinstance(value, str) or any(ord(c) < 32 for c in value):
        return False
    try:
        return len(value.encode('utf-8')) <= 64
    except UnicodeError:
        return False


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
    # Match the native forge_item envelope. Item::kNoDurability (255)
    # represents equipment that never wears out.
    wear = spec.get('durability')
    model = spec.get('model_var', -1)
    return (type(wear) is int and (0 <= wear <= 100 or wear == 255)
            and _label(spec.get('name', '')) and _label(spec.get('maker_mark', ''))
            and type(model) is int and -1 <= model <= 1000
            and type(spec.get('flags', 0)) is int and isinstance(props, list) and len(props) <= 6
            and all(isinstance(prop, dict) and _text(prop.get('kind')) for prop in props))


def single_return(row):
    return valid_item(row) and row.get('count', 1) == 1


def readable(player):
    """An existing reservation has separate identity and settlement checks."""
    credits = player.get('bank_credits', 0)
    items = player.get('bank_items', [])
    return (type(credits) is int and credits >= 0 and isinstance(items, list)
            and all(valid_item(item) for item in items))
