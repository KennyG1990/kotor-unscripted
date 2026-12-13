"""Resolve party chat membership without enrolling or reloading characters."""
import sqlite3

from ..cluster_store import profile_payload, profile_version
from . import admission


def _valid_id(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    return value if type(value) is int and value > 0 else 0


def party_id(daemon, name):
    pid = _membership(daemon, name)
    return 0 if pid in getattr(daemon, '_paused_parties', ()) else pid


def _membership(daemon, name):
    """Prefer an active group, otherwise compare detached storage with local progress."""
    if not name or admission.held(daemon, name) or name in getattr(daemon, '_weekly_refresh_required', ()):
        return 0
    try:
        group = daemon._party_of(name)
        if group is not None:
            return _valid_id(group.get('id'))

        current = daemon.players.get(name)
        store = getattr(daemon, 'cluster_store', None)
        if store is None:
            return 0

        observed = {}
        disk = store.load_player(name, include_vault=False, versions=observed)
        if disk is None or disk.get('name') != name or name not in observed:
            return 0
        if current is not None:
            if current.get('name') != name:
                return 0
            known = daemon._profile_versions.get(name)
            if known == observed[name]:
                # A local departure must override a still-saved membership.
                return _valid_id(current.get('party_id'))
            if known is None or profile_version(profile_payload(current)) != known:
                return 0  # Both versions changed. Only the save owner may reconcile.
        return _valid_id(disk.get('party_id'))
    except (sqlite3.Error, OSError, AttributeError, TypeError, ValueError, RecursionError):
        return 0
