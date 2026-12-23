"""Save a continuing guest's changed level and native character as one unit."""
import sqlite3
import time

from ..cluster_store import profile_payload, profile_version
from . import transit, vaults


def _binding(profile):
    return tuple(profile.get(k) for k in ('vault_connection', 'owner_token', 'vault_b64'))


def present(guest):
    # Native status may identify a guest before a live creature exists.
    return type(guest.get('level')) is int and guest['level'] > 0


def capture(daemon, sessions):
    # The native console splits on whitespace. Select the exact key from
    # an unfiltered response when a connection cannot be a single argument.
    key = next(iter(sessions.values())).key
    return vaults.capture(daemon, sessions, filtered=not any(c.isspace() for c in key))


def _save(daemon, name, identity, level, player):
    from ..mmo_progression import effective_level
    from . import admission

    store = daemon.cluster_store
    # Read before calling the host. Never hold the database lock across an export.
    observed = {}
    base = store.load_player(name, include_vault=True, versions=observed)
    if not base or _binding(base) != _binding(player) or name in daemon._weekly_refresh_required:
        return False
    if observed[name] == daemon._profile_versions.get(name):
        base = player
    elif (profile_version(profile_payload(player)) != daemon._profile_versions.get(name)
          or base.get('last_level') != player.get('last_level')):
        return False
    # A clean cache may predate a payroll deposit. Retain all fresh fields.
    sessions = vaults.roster([identity])
    key, token, payload = capture(daemon, sessions)[name]
    if (key, token) != _binding(base)[:2]:
        return False
    rows = admission.checked_roster(daemon.host.state('netstatus'))['clients']
    names, keys, _ = admission.conflicts([rows])
    if (admission.folded(name) in names or admission.folded(key) in keys
            or not transit.matches_roster(identity, rows, numeric_guard=False)):
        return False
    live = next(row['guest'] for row in rows if transit.same_session(identity, row))
    if not present(live) or effective_level(live, base, daemon.config.galaxy_mode) != level:
        return False

    updated = dict(base, last_level=level, vault_b64=payload)
    versions = {}
    with store.transaction():
        current = {}
        saved = store.load_player_unlocked(name, include_vault=True, versions=current)
        if current != observed or not saved or _binding(saved) != _binding(base):
            return False
        store.save_players_unlocked({name: updated}, write_vaults=True, versions=versions)
    player.clear()
    player.update(updated)
    daemon._profile_versions.update(versions)
    daemon._dirty_players.discard(name)
    on_persisted = getattr(daemon, '_on_vault_persisted', None)
    if callable(on_persisted):
        try:
            on_persisted([name])
        except Exception:
            pass
    return True


def confirm(daemon, name, identity, guest):
    """A declined checkpoint joins the existing admission hold before other writes."""
    from . import admission
    from ..mmo_progression import effective_level

    now = time.monotonic()
    if now < daemon._level_retry.get(name, 0):
        return False
    player = daemon.players.get(name)
    if (name not in daemon._active_guest_names or not player or not player.get('vault_connection')
            or admission.recently_evicted(daemon, name, now=now)):
        return name not in daemon._level_retry
    level = effective_level(guest, player, daemon.config.galaxy_mode)
    if level == player.get('last_level') and name not in daemon._level_retry:
        return True
    try:
        if _save(daemon, name, identity, level, player):
            daemon._level_retry.pop(name, None)
            return True
    except (KeyError, ValueError, TypeError, AttributeError, RuntimeError, OSError, sqlite3.Error):
        pass
    daemon._level_retry[name] = time.monotonic() + 1.0
    return False
