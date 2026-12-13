"""Read the complete legacy player map before enrolling anyone in a new world."""
from .legacy_import import ImportRefused, read_document


def _complete(name, row):
    if not name or name != name.strip() or not isinstance(row, dict) or row.get('name', name) != name:
        return False
    key = row.get('vault_connection', '')
    payload = row.get('vault_b64', '')
    token = row.get('owner_token', '')
    if type(token) is int and token >= 0:
        token = str(token)
    if any(not isinstance(v, str) or v.strip() != v for v in (token, key, payload)):
        return False
    # Older tokens are opaque. A separate connection must have a vault
    # row, or stripping that field from the profile loses its binding.
    return not key or bool(payload) or token not in ('', '0')


def _checked(data):
    if any(not _complete(key, row) for key, row in data.items()):
        raise ImportRefused('Incomplete legacy character records. Check players.json and its backup.')
    return data


def read_players(directory):
    """Missing both is a new world. Only a broken document permits backup recovery."""
    primary = read_document(directory / 'players.json')
    if isinstance(primary, dict):
        return _checked(primary)
    backup = read_document(directory / 'players.json.bak')
    if isinstance(backup, dict):
        return _checked(backup)
    if primary is None and backup is None:
        return None
    raise ImportRefused('Legacy character data unreadable. Restore players.json or its backup and retry.')
