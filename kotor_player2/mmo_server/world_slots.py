"""Resolve the one durable manual world in a shard's private engine directory."""
from pathlib import Path
import re

# Native savegame.h reserves 0, 1 and 999999 for quick, auto and area saves.
AREA_CHECKPOINT = 999999


def _require_local(path):
    if path.is_symlink() or getattr(path, 'is_junction', lambda: False)():
        raise ValueError('Linked server save directory or file. Check the shard before starting.')


def existing_slot(shard_dir):
    """Check legacy slots without trusting timestamps or boot order."""
    shard = Path(shard_dir)
    host = shard / 'host'
    root = host / 'saves'
    for path in (shard, host, root):
        _require_local(path)
        try:
            path.stat()
        except FileNotFoundError:
            return None
        if not path.is_dir():
            raise ValueError('Invalid server save directory.')
    found = None
    for child in root.iterdir():
        match = re.match(r'^([0-9]{6})(?: |$)', child.name)
        if not match:
            continue
        slot = int(match[1])
        if slot in (0, 1, AREA_CHECKPOINT):
            continue
        if found is not None:
            raise ValueError('Multiple server worlds in this shard. Resolve the save conflict before starting.')
        _require_local(child)
        for name in ('SAVEGAME.sav', 'savenfo.res'):
            item = child / name
            _require_local(item)
            if not item.is_file() or not item.stat().st_size:
                raise ValueError('Incomplete server world. Restore the shard before starting.')
        found = slot
    return found


def choose_slot(shard_dir, configured, *, gateway):
    if not 2 <= configured < AREA_CHECKPOINT:
        raise ValueError('The server save slot must be between 2 and 999998.')
    prior = existing_slot(shard_dir)
    if gateway and prior is not None and prior != configured:
        raise ValueError('Configured gateway slot differs from the stored world. Check the server settings.')
    # All hosts have separate save roots. They can safely use the same slot.
    return prior if prior is not None else configured


def check_resumed(status, slot):
    if status.get('resumed') is not True or status.get('saveSlot') != slot:
        raise ValueError('The server did not restore its saved world. Startup cancelled without saving.')
