"""Read the complete legacy player map before enrolling anyone in a new world."""
import json
import stat


class ImportRefused(ValueError):
    """A fixed operator message. Never include the contents of a player file."""


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ImportRefused('Duplicate legacy player data. Check players.json and its backup.')
        result[name] = value
    return result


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


def _read(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    except OSError:
        raise ImportRefused('Legacy player file unavailable. Check storage and retry.') from None
    if not stat.S_ISREG(info.st_mode):
        raise ImportRefused('Expected a regular legacy player file. Check storage and retry.')
    try:
        raw = path.read_bytes()
    except OSError:
        raise ImportRefused('Legacy player file unavailable. Check storage and retry.') from None
    try:
        data = json.loads(raw.decode('utf-8-sig'), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError):
        return _DAMAGED
    if not isinstance(data, dict):
        return _DAMAGED
    if any(not _complete(key, row) for key, row in data.items()):
        raise ImportRefused('Incomplete legacy character records. Check players.json and its backup.')
    return data


_DAMAGED = object()


def read_players(directory):
    """Missing both is a new world. Only a broken document permits backup recovery."""
    primary = _read(directory / 'players.json')
    if isinstance(primary, dict):
        return primary
    backup = _read(directory / 'players.json.bak')
    if isinstance(backup, dict):
        return backup
    if primary is None and backup is None:
        return None
    raise ImportRefused('Legacy character data unreadable. Restore players.json or its backup and retry.')
