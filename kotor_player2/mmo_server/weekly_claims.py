"""Reserve weekly payouts before external effects. Never replay an uncertain grant."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import sqlite3

from ..cluster_store import profile_payload, profile_version


class StaleProfile(Exception):
    """Another server has changed this character since our last read."""


@dataclass(frozen=True)
class Reservation:
    name: str
    week: str
    slots: tuple[str, ...]
    profile: str | None

    @property
    def keys(self):
        return [(self.name.strip().casefold(), self.week, slot) for slot in self.slots]


def report(daemon, reason):
    daemon.last_give_error = reason
    record = getattr(daemon, 'report_reward_error', None)
    if record:
        record(reason)
    return False, reason


@contextmanager
def _transaction(store):
    # Releasing a savepoint would leave the reservation subject to outer rollback.
    if store._tx_conn is not None:
        raise RuntimeError('Weekly claim requires a separate transaction')
    with store.lock:
        if store._tx_conn is not None:
            raise RuntimeError('Weekly claim requires a separate transaction')
        with store.transaction_unlocked() as db:
            yield db


def _profile(db, name):
    row = db.execute('SELECT profile_json FROM players WHERE name = ?', (name,)).fetchone()
    return row[0] if row else None


def _status(db, name, week):
    key = name.strip().casefold()
    history = dict(db.execute(
        'SELECT slot, confirmed FROM weekly_claims WHERE player_key = ? AND week = ?',
        (key, week),
    ))
    # Pre-reservation profiles used case-sensitive keys. SQLite NOCASE only
    # folds ASCII. Scan names on the occasional menu/claim, not every tick.
    for (alias,) in db.execute('SELECT name FROM players'):
        if alias != name and alias.strip().casefold() == key:
            previous = json.loads(_profile(db, alias)).get('weekly_bounties') or {}
            if previous.get('week_key') == week:
                for slot in previous.get('claimed', []):
                    history.setdefault(slot, 1)
    return history


def statuses(daemon, name, week):
    store = daemon.cluster_store
    try:
        with store.lock, store._use_conn_unlocked() as db:
            return _status(db, name, week)
    except Exception:
        report(daemon, 'Weekly claim history unavailable. Reopen the menu.')
        return None


def health_check(store):
    """Count pending slots, including in-flight deliveries, without exposing profiles."""
    unavailable = 'Weekly reward history unavailable'
    try:
        # A separate read-only handle cannot create an absent database or
        # mistake an uncommitted confirmation for a successful payout.
        if store._tx_conn is not None:
            return False, unavailable
        store.require_database()
        uri = store.db_path.absolute().as_uri() + '?mode=ro'
        with closing(sqlite3.connect(uri, uri=True, timeout=0.1)) as db:
            store.require_database()
            count, = db.execute('SELECT COUNT(*) FROM weekly_claims WHERE confirmed=0').fetchone()
    except (sqlite3.Error, OSError):
        return False, unavailable
    if count:
        return True, f"{count} weekly reward slot{'s' if count != 1 else ''} pending. Review before retrying."
    return True, None


def label(history, claimed, contract, count):
    slot = contract['slot']
    if history is None or history.get(slot) == 0:
        return 'REVIEW'
    if slot in claimed or slot in history:
        return 'CLAIMED'
    return 'READY' if count >= contract['target'] else f"{count}/{contract['target']}"


def reserve(daemon, name, week, candidates, claimed):
    if name in daemon._weekly_refresh_required:
        raise StaleProfile
    if not name.strip():
        raise ValueError('Missing weekly recipient')
    with _transaction(daemon.cluster_store) as db:
        profile = _profile(db, name)
        if (profile_version(profile) if profile is not None else None) != daemon._profile_versions.get(name):
            raise StaleProfile
        previous = (json.loads(profile) if profile else {}).get('weekly_bounties') or {}
        # A stale shard must not replace another shard's profile or legacy claims.
        if previous.get('week_key') == week and not claimed.issuperset(previous.get('claimed', [])):
            raise StaleProfile
        existing = _status(db, name, week)
        slots = tuple(slot for slot in candidates if slot not in existing)
        ticket = Reservation(name, week, slots, profile)
        result = db.executemany(
            'INSERT INTO weekly_claims (player_key, week, slot) VALUES (?, ?, ?)', ticket.keys,
        )
        if result.rowcount != len(slots):
            raise RuntimeError('Weekly reservation incomplete')
    return ticket


def _pending_state(daemon, name):
    row = daemon.players.get(name) or {}
    return (profile_version(profile_payload(row)), row.get('vault_connection'), row.get('vault_b64'))


def retry_menu_reload(daemon, name):
    """Only retry a failed weekly reload if nothing has changed locally since failure."""
    pending = getattr(daemon, '_weekly_failed_reload', {})
    if name not in pending or name not in daemon._weekly_refresh_required:
        return
    if pending[name] != _pending_state(daemon, name):
        return
    try:
        daemon._ensure_player(name, refresh_from_disk=True, weekly_rollback=True)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        return
    if name not in daemon._weekly_refresh_required:
        pending.pop(name, None)


def recover(daemon, name, reason):
    # Even a failure in an earlier leg (e.g. crafting) can coincide with a
    # concurrent profile update. Do not flush speculative state on autosave.
    daemon._weekly_refresh_required.add(name)
    try:
        daemon._ensure_player(name, refresh_from_disk=True, weekly_rollback=True)
        if name not in daemon._profile_versions:
            # Loading an unreadable row can also return None. Only a genuinely
            # new character has nothing on disk that an autosave could replace.
            store = daemon.cluster_store
            with store.lock, store._use_conn_unlocked() as db:
                if _profile(db, name) is None:
                    daemon._weekly_refresh_required.discard(name)
    except Exception:
        reason = 'Weekly profile could not be reloaded. Operator review required.'
    if name in daemon._weekly_refresh_required:
        if not hasattr(daemon, '_weekly_failed_reload'):
            daemon._weekly_failed_reload = {}
        daemon._weekly_failed_reload[name] = _pending_state(daemon, name)
    return report(daemon, reason)


def finish(daemon, ticket, player, confirmed):
    """Only this attempt's slots can be confirmed. No host calls inside this transaction."""
    store = daemon.cluster_store
    versions = {}
    with _transaction(store) as db:
        if _profile(db, ticket.name) != ticket.profile:
            raise StaleProfile
        store.save_players_unlocked({ticket.name: player}, versions=versions)
        if profile_version(_profile(db, ticket.name)) != versions[ticket.name]:
            raise RuntimeError('Weekly profile not saved')
        if confirmed:
            result = db.executemany(
                'UPDATE weekly_claims SET confirmed = 1 '
                'WHERE player_key = ? AND week = ? AND slot = ? AND confirmed = 0',
                ticket.keys,
            )
            if result.rowcount != len(ticket.slots):
                raise RuntimeError('Weekly confirmation incomplete')
    daemon._profile_versions.update(versions)
