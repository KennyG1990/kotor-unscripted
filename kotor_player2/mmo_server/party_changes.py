"""Publish a membership change only when every affected profile can be saved."""
import sqlite3

from ..cluster_store import profile_payload, profile_version, transaction_held
from . import party_restore, profile_refresh, travel_profiles


def _commit(daemon, party, name, joining, destination=None):
    store = daemon.cluster_store
    if transaction_held(store.lock) or transaction_held(daemon.shared_players_lock):
        return False
    pid = party['id']
    leader = party['leader']
    local = list(party['members'])
    if pid in daemon._paused_parties or (name in local) == joining:
        return False
    versions = {}
    player = daemon._ensure_player(name)
    if party_restore.number(player) != (0 if joining else pid):
        return False
    with store.transaction() as db:
        saved = party_restore.stored(db, pid)
        if not set(local).issubset(saved) or (joining and (len(saved) >= 4 or name in saved)):
            return False
        if any(owner and owner != leader for owner in saved.values()):
            return False
        changed = {name: dict(player, party_id=pid if joining else 0, party_leader=leader if joining else '')}
        if destination:
            changed[name]['ship_planet'] = destination
        succession = not joining and leader == name
        # Introducing a first explicit leader must update every legacy member.
        if succession or (joining and not all(saved.values())):
            if set(local) != set(saved):
                return False
            remaining = [member for member in local if member != name]
            successor = remaining[0] if succession and remaining else leader
            for member in remaining:
                changed[member] = dict(daemon.players[member], party_leader=successor)
        travel_profiles.check_batch(daemon, changed, refresh=False)
        for key, row in changed.items():
            if row.get('name') != key:
                raise ValueError('Wrong character')
            profile_refresh.verify_vault(db, key, row)
        store.save_players_unlocked(changed, versions=versions)
        for key, row in changed.items():
            payload = profile_payload(row)
            observed = db.execute('SELECT profile_json FROM players WHERE name=?', (key,)).fetchone()
            if observed != (payload,) or versions.get(key) != profile_version(payload):
                raise RuntimeError('Incomplete party update')
            profile_refresh.verify_vault(db, key, row)
        expected = set(saved) | {name} if joining else set(saved) - {name}
        if set(party_restore.stored(db, pid)) != expected:
            raise RuntimeError('Incomplete party membership')
    daemon._profile_versions.update(versions)
    for member, row in changed.items():
        daemon.players[member].update(row)
    return True


def commit(daemon, party, name, *, joining=False, destination=None):
    try:
        return _commit(daemon, party, name, joining, destination)
    except (OSError, sqlite3.Error, ValueError, KeyError, TypeError, AttributeError, RuntimeError):
        return False
