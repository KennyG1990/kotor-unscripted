"""Commit ordinary profile changes only over the version observed by this area."""
from contextlib import nullcontext

from ..cluster_store import profile_version, transaction_held
from . import travel_profiles


def _unchanged(db, name, known, player):
    row = db.execute('SELECT profile_json FROM players WHERE name=?', (name,)).fetchone()
    if (profile_version(row[0]) if row else None) != known:
        return False
    # A profile-only save must never restore cached bytes over a legacy vault.
    if player.get('vault_b64') and not player.get('vault_connection'):
        binding = db.execute('SELECT connection_name, owner_token, vault_b64 FROM player_vaults WHERE name=?',
                             (name,)).fetchone()
        return binding is None or (not binding[0] and binding[1] == player.get('owner_token')
                                   and binding[2] == player['vault_b64'])
    return True


def flush(daemon, records, *, targeted):
    store = daemon.cluster_store
    versions = {}
    conflicts = set()
    # A savepoint can be rolled back after the caller thinks this save succeeded.
    # Reject nesting before acquiring a possibly non-reentrant store lock.
    if transaction_held(store.lock) or transaction_held(daemon.shared_players_lock):
        raise RuntimeError('Profile save requires a separate transaction')
    shared = daemon.shared_players_lock
    outer = shared if shared is not None and shared is not store.lock else nullcontext()
    with outer, store.transaction() as db:
        # Inspect every participant before writing. Targeted actions commit as
        # a group. A routine flush can save the other players independently.
        for name in records:
            if _unchanged(db, name, daemon._profile_versions.get(name), records[name]):
                continue
            try:
                travel_profiles._snapshot(daemon, name, store)
            except travel_profiles.Paused:
                conflicts.add(name)
        if conflicts and targeted:
            raise travel_profiles.Paused('Profile conflict. Save paused pending reconciliation.')
        ready = {name: row for name, row in records.items() if name not in conflicts}
        if ready:
            store.save_players_unlocked(ready, versions=versions)
    daemon._profile_versions.update(versions)
    return conflicts
