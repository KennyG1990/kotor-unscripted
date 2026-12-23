"""Resolve the public Player2 game registration separately from private player preferences."""
import json
from pathlib import Path
from uuid import UUID

SHIPPED_GAME_FILE = 'player2-game.json'
UNREGISTERED = str(UUID(int=0))
_LEGACY_PLACEHOLDER = '00000000-0000-4000-8000-000000000001'


def valid_game_id(value):
    try:
        gid = str(UUID(str(value).strip()))
    except ValueError:
        return ''
    return '' if gid in (UNREGISTERED, _LEGACY_PLACEHOLDER) else gid


def _read(path):
    try:
        if path.is_symlink() or path.stat().st_size > 1024 * 1024:
            return ''
        data = json.loads(path.read_text(encoding='utf-8'))
        return valid_game_id(data.get('game_client_id')) if isinstance(data, dict) else ''
    except (OSError, ValueError):
        return ''


def shipped_game_id(root):
    return _read(Path(root) / SHIPPED_GAME_FILE) if root else ''


def project_game_id(root):
    """An installed registration outranks an older profile. A source lab can supply its own."""
    return shipped_game_id(root) or _read(Path(root) / 'local/player2/profile.json')
