"""Move a stored crafting good without dispatching a game command."""
from contextlib import nullcontext
from copy import deepcopy

from . import admission, bank_credits, bank_state, travel_profiles


def _credit(manager, record, meta):
    from ..crafting.catalog import AUGMENT_ESSENCES, MAX_ESSENCE_STOCK

    kind = meta['craft_kind']
    if kind == 'subcomponent':
        sub = meta['subcomponent']
        parts = record.setdefault('subcomponents', [])
        if not isinstance(parts, list) or not isinstance(sub.get('sub_id'), str) or not sub['sub_id']:
            raise ValueError('Incomplete part')
        if any(p['sub_id'].casefold() == sub['sub_id'].casefold() for p in parts):
            raise ValueError('Duplicate part')
        if len(parts) >= 36:
            return 'sub-component locker is full'
        parts.append(deepcopy(sub))
        return None

    if kind == 'essence':
        key = meta['essence_id'].strip().lower()
        counts = record.setdefault('essences', {})
        if key not in AUGMENT_ESSENCES:
            raise ValueError('Unknown essence')
    elif kind == 'schematic':
        key, _ = manager._normalize_schematic_scroll_id(meta['blueprint_id'])
        counts = record.setdefault('schematic_scrolls', {})
        if not key:
            raise ValueError('Unknown schematic')
    else:
        raise ValueError('Unsupported bank entry')
    if not isinstance(counts, dict) or any(type(n) is not int or n < 0 for n in counts.values()):
        raise ValueError('Invalid crafting stock')
    if kind == 'essence' and key not in counts and sum(counts.values()) >= MAX_ESSENCE_STOCK:
        return 'essence pouch full'
    counts[key] = counts.get(key, 0) + 1
    return None


def withdraw(daemon, row, name, player, index, original, revision):
    if admission.service_blocked(daemon, name):
        return False, f"{name}: hyperspace transit in progress - bank unavailable until arrival."
    manager = getattr(daemon, 'craft_mgr', None)
    store = daemon.cluster_store
    if (manager is None or store is None or manager.cluster_store is not store
            or 'bank_pending' in player):
        return bank_credits._review(daemon)
    entry = original[index]
    key = name.strip().lower()
    try:
        bank_credits._connection(daemon, row, name)
        # Match the crafting manager's lock order, acquiring a plain shared lock once.
        guard = nullcontext() if manager.lock is store.lock else manager.lock
        with guard, store.lock:
            if (daemon.players.get(name) is not player or daemon._profile_versions.get(name) != revision
                    or not bank_state.readable(player) or player.get('bank_items') != original
                    or 'bank_pending' in player):
                return bank_credits._review(daemon)
            cache = manager.data['players']
            if type(cache) is not dict:
                raise ValueError('Crafting cache unavailable')
            versions = {}
            previous = player['bank_items']
            try:
                with store.transaction_unlocked():
                    travel_profiles.check_batch(daemon, [name], refresh=False)
                    record = store.read_locker_unlocked(key)
                    if record is None:
                        record = manager._empty_crafter(name)
                    elif record.get('name', name) != name:
                        raise ValueError('Locker owner changed')
                    error = _credit(manager, record, entry['metadata'])
                    if error:
                        return False, f'{name}: {error}. Item remains in your Vault.'
                    if entry.get('count', 1) == 1:
                        original.pop(index)
                    else:
                        entry['count'] -= 1
                    player['bank_items'] = original
                    daemon._save_players(names=[name], transaction_versions=versions)
                    store.write_locker_unlocked(key, record)
            except BaseException:
                player['bank_items'] = previous
                raise
            # Never undo a committed debit because a later cache update failed.
            daemon._profile_versions.update(versions)
            cache[key] = record
    except Exception:
        return bank_credits._review(daemon)
    label = entry.get('name') or entry.get('resref')
    return True, f'[BANK] {name} withdrew 1x {label} from Vault.'
