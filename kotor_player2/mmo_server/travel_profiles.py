"""Reconcile ship reads against the last observed profile before changing a save."""
from contextlib import contextmanager
from functools import wraps
import sqlite3

from ..cluster_store import profile_payload, profile_version
from . import admission, vaults


class Paused(RuntimeError):
    """Stop this ship action. Existing admission and recovery own held profiles."""


def _pause(daemon, name):
    if name in daemon.players:
        daemon._dirty_players.add(name)
        daemon._held_profiles.add(admission.folded(name))
    daemon.events.append('[TRAVEL] Save changed or unavailable. Travel paused until progress is reconciled.')
    daemon.events = daemon.events[-20:]
    raise Paused


def guarded(action):
    @wraps(action)
    def attempt(*args, **kwargs):
        try:
            return action(*args, **kwargs)
        except Paused:
            return False
    return attempt


def _snapshot(daemon, name, store, *, saving=False, allow_stale_gateway=False):
    if (admission.held(daemon, name)
            or name in daemon._weekly_refresh_required
            or (not allow_stale_gateway and admission.stale_gateway(daemon, name))):
        raise Paused
    current = daemon.players.get(name)
    known = daemon._profile_versions.get(name)
    observed = {}
    disk = store.load_player_unlocked(name, include_vault=True, versions=observed)
    revision = observed.get(name)
    if disk is None:
        # Distinguish a new character from a missing or unreadable existing save.
        with store._use_conn_unlocked() as db:
            exists = db.execute('SELECT 1 FROM players WHERE name=? UNION ALL '
                                'SELECT 1 FROM player_vaults WHERE name=?', (name, name)).fetchone()
        if known is not None or exists:
            _pause(daemon, name)
        return
    if current is not None:
        if (current.get('vault_connection') or current.get('vault_b64') or disk.get('vault_b64')) and (
                (current.get('vault_connection') or name) != (disk.get('vault_connection') or name)
                or vaults.token_id(current.get('owner_token')) != vaults.token_id(disk.get('owner_token'))
                or current.get('vault_b64') != disk.get('vault_b64')):
            _pause(daemon, name)
        if revision == known:
            return
        # A targeted save can leave the dirty flag set on a clean cache.
        if saving or profile_version(profile_payload(current)) != known:
            _pause(daemon, name)
        current.clear()
        current.update(disk)
    else:
        daemon.players[name] = disk
    daemon._profile_versions.update(observed)


def read(daemon, name, *, allow_stale_gateway=False):
    store = getattr(daemon, 'cluster_store', None)
    if store is None:
        return daemon._ensure_player(name, refresh_from_disk=True)
    try:
        with store.lock:
            _snapshot(daemon, name, store, allow_stale_gateway=allow_stale_gateway)
        return daemon._ensure_player(name)
    except (sqlite3.Error, OSError, ValueError):
        _pause(daemon, name)


def check_batch(daemon, names, *, refresh, allow_stale_gateway=False):
    """Pause every divergent profile before returning a failure to a bulk caller."""
    failed = False
    for name in names:
        try:
            if refresh:
                read(daemon, name, allow_stale_gateway=allow_stale_gateway)
            else:
                # The caller holds the store lock, usually inside BEGIN IMMEDIATE.
                _snapshot(daemon, name, daemon.cluster_store, saving=True, allow_stale_gateway=allow_stale_gateway)
        except Paused:
            failed = True
    if failed:
        raise Paused


@contextmanager
def writing(daemon, names, *, allow_stale_gateway=False):
    """Check only participating profiles inside the transaction, after any host I/O."""
    store = getattr(daemon, 'cluster_store', None)
    if store is None:
        yield None
        return
    versions = {}
    with store.transaction():
        check_batch(daemon, names, refresh=False, allow_stale_gateway=allow_stale_gateway)
        yield versions
    daemon._profile_versions.update(versions)


def save(daemon, names, *, allow_stale_gateway=False):
    names = list(dict.fromkeys(names))
    with writing(daemon, names, allow_stale_gateway=allow_stale_gateway) as versions:
        daemon._save_players(names=names, transaction_versions=versions, allow_stale_gateway=allow_stale_gateway)
