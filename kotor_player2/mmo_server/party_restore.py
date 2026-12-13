"""Restore only unambiguous saved parties. Never repair a profile on arrival."""
from collections import defaultdict
import json
import sqlite3

from ..mmo_raids import OPS_CPP_PARTY_OFFSET
from . import party_identity


def number(profile):
    try:
        return party_identity._number(profile.get('party_id', 0))
    except ValueError:
        return -1


def _groups(records):
    groups = defaultdict(dict)
    for name, profile in records:
        pid = number(profile)
        if pid:
            groups[pid][name] = profile.get('party_leader', '')
    return groups


def _ambiguous(pid, members):
    if not 0 < pid <= OPS_CPP_PARTY_OFFSET or len(members) > 4:
        return True
    if any(not isinstance(leader, str) or leader != leader.strip() for leader in members.values()):
        return True
    leaders = set(members.values())
    # A leaderless legacy roster can use its area-local display leader.
    # Never mix it with a different group that has an explicit captain.
    return len(leaders) > 1 or any(owner and owner not in members for owner in leaders)


def stored(db, pid):
    records = ((name, json.loads(raw)) for name, raw in db.execute('SELECT name, profile_json FROM players'))
    members = _groups(records).get(pid, {})
    if _ambiguous(pid, members):
        raise ValueError('Conflicting party records')
    return members


def _pause(daemon, pid):
    if pid not in daemon._paused_parties:
        daemon._paused_parties.add(pid)
        daemon.events.append('[PARTY] Conflicting saved party. Operator review required before regrouping.')
        daemon.events = daemon.events[-20:]
    daemon.parties.pop(pid, None)
    for name, invite in list(daemon.party_invites.items()):
        if invite == pid:
            daemon.party_invites.pop(name)


def initialize(daemon):
    daemon._paused_parties = daemon.cluster_store.paused_parties
    for pid, members in _groups(daemon.players.items()).items():
        if _ambiguous(pid, members):
            _pause(daemon, pid)


def paused(daemon, profile):
    return number(profile) in getattr(daemon, '_paused_parties', ())


def restore(daemon, name, profile):
    pid = number(profile)
    if not pid or paused(daemon, profile) or daemon._party_of(name) is not None:
        return
    store = daemon.cluster_store
    try:
        with store.lock, store._use_conn_unlocked() as db:
            members = stored(db, pid)
        if name not in members or members[name] != profile.get('party_leader', ''):
            raise ValueError('Unconfirmed party member')
        group = daemon.parties.get(pid)
        if group and not set(group['members']).issubset(members):
            raise ValueError('Stale membership')
    except (ValueError, OSError, sqlite3.Error, TypeError, AttributeError, RecursionError):
        _pause(daemon, pid)
        return
    if not group:
        group = dict(id=pid, leader=members[name] or name, members=[])
        daemon.parties[pid] = group
    group['members'].append(name)
