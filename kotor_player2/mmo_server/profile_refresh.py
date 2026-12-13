"""Read a requested profile refresh before publishing any new save revision."""
import sqlite3
from contextlib import contextmanager

from ..cluster_store import profile_payload, profile_version
from . import admission, travel_profiles, vaults


def _digest(row):
    return profile_version(profile_payload(row))


def initialize(daemon, name, row, apply_defaults):
    """Remember defaults on a clean legacy record once, never bless subsequent edits."""
    known = daemon._profile_versions.get(name)
    baselines = daemon._initialized_profiles
    if known is None or baselines.get(name, (None,))[0] == known:
        apply_defaults(row)
        return
    try:
        clean = _digest(row) == known
        if not clean and row.get('name') == name:
            # The loader supplies the key missing from some legacy payloads.
            clean = _digest({k: v for k, v in row.items() if k != 'name'}) == known
    except (ValueError, TypeError, RecursionError):
        # Existing fleet normalization can repair legacy non-finite values.
        clean = False
    apply_defaults(row)
    baselines[name] = (known, _digest(row) if clean else None)


def _matches_unversioned(daemon, name, current, disk):
    # Startup can load a full snapshot without a revision. A destination
    # can also have an empty starter shell with the newly seeded vault.
    binding = ('vault_connection', 'owner_token', 'vault_b64')
    if any(current.get(k) != disk.get(k) for k in binding):
        return False
    if current == disk:
        return True
    if name in daemon._active_guest_names or not current.get('vault_b64') or not current.get('vault_connection'):
        return False
    shell = daemon._new_player_record(name)
    shell.update({k: disk.get(k) for k in binding})
    return current == shell


def _read(store, name, observed, *, include_vault):
    disk = store.load_player_unlocked(name, include_vault=include_vault, versions=observed)
    if disk is None:
        with store._use_conn_unlocked() as db:
            if db.execute('SELECT 1 FROM players WHERE name=? UNION ALL '
                          'SELECT 1 FROM player_vaults WHERE name=?', (name, name)).fetchone():
                raise ValueError('Unreadable profile')
    elif disk.get('name') != name or name not in observed:
        raise ValueError('Profile mismatch')
    return disk


def refresh(daemon, name, current):
    """Return a replacement only when the original hot profile is still clean."""
    if name in daemon._weekly_refresh_required:
        raise travel_profiles.Paused('Weekly recovery required')
    store = daemon.cluster_store
    known = daemon._profile_versions.get(name)
    observed = {}
    try:
        with store.lock:
            disk = _read(store, name, observed, include_vault=current is None or known is None)
            if current is not None and known is not None:
                # The native inventory can change without advancing the profile.
                # Check it in SQLite without loading a second copy of the blob.
                with store._use_conn_unlocked() as db:
                    binding = db.execute(
                        'SELECT connection_name, owner_token, vault_b64 = ? FROM player_vaults WHERE name=?',
                        (current.get('vault_b64') or '', name),
                    ).fetchone()
                if binding is not None:
                    key, token, matches = binding
                    if ((key or name) != (current.get('vault_connection') or name)
                            or token != current.get('owner_token') or not matches):
                        raise ValueError('Changed vault')
                elif current.get('vault_b64') or current.get('vault_connection'):
                    raise ValueError('Missing vault')
        if disk is None and known is not None:
            raise ValueError('Profile missing')
        if current is not None:
            if current.get('name') != name:
                raise ValueError('Character mismatch')
            if known == observed.get(name):
                return None
            if known is None:
                if not _matches_unversioned(daemon, name, current, disk):
                    raise ValueError('Untracked progress')
            elif (digest := _digest(current)) != known and daemon._initialized_profiles.get(name) != (known, digest):
                raise ValueError('Competing changes')
    except (sqlite3.Error, OSError, ValueError, TypeError, RecursionError):
        if current is not None:
            daemon._dirty_players.add(name)
            daemon._held_profiles.add(admission.folded(name))
        raise travel_profiles.Paused('Character refresh paused') from None
    daemon._profile_versions.update(observed)
    return disk


@contextmanager
def action(daemon, speaker, guest):
    """End just this interaction if progress cannot be reconciled."""
    try:
        yield
    except (travel_profiles.Paused, vaults.OwnerConflict):
        try:
            daemon._say_private(speaker, guest, '[SAVE] Action paused. Character progress needs review.')
        except (travel_profiles.Paused, vaults.OwnerConflict):
            # A ship fallback cannot resolve a held profile to a private phase.
            pass
