"""Form a strike party in the same transaction as its world-wide number."""
import json
import sqlite3

from ..cluster_store import profile_payload, profile_version, transaction_held
from ..mmo_raids import OPS_CPP_PARTY_OFFSET
from . import admission, profile_refresh, travel_profiles


def _number(value):
    if isinstance(value, str) and value.isascii() and value.isdecimal():
        value = int(value)
    if type(value) is not int or value < 0:
        raise ValueError('Invalid party number')
    return value


def _last(db):
    return db.execute("SELECT value FROM schema_meta WHERE key='last_party_id'").fetchone()


def _advance(db, pid):
    result = db.execute(
        "INSERT INTO schema_meta(key,value) VALUES('last_party_id',?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value", (str(pid),),
    )
    if result.rowcount != 1 or _last(db) != (str(pid),):
        raise RuntimeError('Party number reservation failed')


def remember_existing(store, players):
    # Before a pre-upgrade party can disband, reserve its number even when
    # another area will be the first to form a new group.
    highest = 0
    for player in players.values():
        try:
            highest = max(highest, _number(player.get('party_id', 0)))
        except ValueError:
            continue  # _issue refuses unreadable membership, even after startup.
    if highest:
        with store.transaction() as db:
            row = _last(db)
            try:
                current = _number(row[0]) if row else 0
            except ValueError:
                return  # Do not repair a malformed sequence by guessing.
            if current < highest:
                _advance(db, highest)


def _issue(db, daemon):
    # A dissolved party may still have pending invitations. Never fill gaps.
    row = _last(db)
    last = _number(row[0]) if row else 0
    # Old worlds have no sequence. Also check for profiles saved by an
    # earlier version of the server since the last allocation.
    for (raw,) in db.execute('SELECT profile_json FROM players'):
        record = json.loads(raw)
        if not isinstance(record, dict):
            raise ValueError('Unreadable membership')
        last = max(last, _number(record.get('party_id', 0)))
    last = max(last, max(daemon.parties, default=0), max(daemon.party_invites.values(), default=0))
    if last >= OPS_CPP_PARTY_OFFSET:
        raise RuntimeError('No party numbers left')
    _advance(db, last + 1)
    return last + 1


def create(daemon, name):
    """Return a committed group or leave the character and invites untouched."""
    store = daemon.cluster_store
    if (store is None or transaction_held(store.lock) or transaction_held(daemon.shared_players_lock)
            or admission.held(daemon, name) or name in daemon._weekly_refresh_required):
        return None
    try:
        live = daemon._ensure_player(name)
        if live.get('name') != name or _number(live.get('party_id', 0)) or live.get('party_leader'):
            return None
        versions = {}
        with store.transaction() as db:
            travel_profiles.check_batch(daemon, [name], refresh=False)
            profile_refresh.verify_vault(db, name, live)
            pid = _issue(db, daemon)
            founder = dict(live, party_id=pid, party_leader=name)
            store.save_players_unlocked({name: founder}, versions=versions)
            payload = profile_payload(founder)
            stored = db.execute('SELECT profile_json FROM players WHERE name=?', (name,)).fetchone()
            if (stored != (payload,) or versions.get(name) != profile_version(payload)
                    or _last(db) != (str(pid),)):
                raise RuntimeError('Party publication incomplete')
            profile_refresh.verify_vault(db, name, live)
    except (OSError, sqlite3.Error, ValueError, TypeError, RuntimeError):
        return None

    live.update(party_id=pid, party_leader=name)
    daemon._profile_versions.update(versions)
    daemon.party_invites.pop(name, None)
    party = dict(id=pid, leader=name, members=[name])
    daemon.parties[pid] = party
    return party
