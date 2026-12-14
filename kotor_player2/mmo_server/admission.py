"""Decide which observed guests may use character services this tick."""
from collections import Counter
from dataclasses import dataclass
import sqlite3
import time

from ..cluster_store import profile_version
from . import level_checkpoint, transit, vaults


@dataclass
class Poll:
    net: dict
    dump: dict
    chat: object
    chat_events: object
    events: object
    actions: object


def folded(value):
    return str(value or '').strip().casefold()


def character(client):
    return (client.get('guest') or {}).get('name') or client.get('name') or ''


def checked_roster(net):
    """An unavailable or malformed roster never establishes a departure."""
    if not isinstance(net, dict) or not isinstance(net.get('clients'), list):
        raise ValueError('Missing host roster')
    for row in net['clients']:
        if not isinstance(row, dict) or type(row.get('id')) is not int:
            raise ValueError('Invalid client row')
        guest = row.get('guest')
        if guest is not None and not isinstance(guest, dict):
            raise ValueError('Invalid guest row')
        actor = (guest or {}).get('id')
        if actor is not None and type(actor) is not int:
            raise ValueError('Invalid guest identifier')
        for record in (row, guest or {}):
            if record.get('name') is not None and not isinstance(record['name'], str):
                raise ValueError('Invalid roster name')
    return net


def conflicts(rosters):
    """Connection IDs are local. Character and native vault names span all areas."""
    names, keys = Counter(), Counter()
    for clients in rosters:
        for client in clients:
            guest = client.get('guest') or {}
            if guest.get('id'):
                names[folded(character(client))] += 1
            keys[folded(client.get('name') or character(client))] += 1
    return {n for n in names if names[n] > 1}, {k for k in keys if keys[k] > 1}, set(names)


def _resume(daemon, name, owners=None):
    """Commit suspended work before payroll refresh or eviction, never over newer data."""
    if not held(daemon, name) or (
            name not in daemon._dirty_players and name not in daemon._active_guest_names):
        return True
    store = daemon.cluster_store
    versions = {}
    with store.transaction() as db:
        if owners is not None and owners != vaults.stored_owners(db):
            return False
        row = db.execute('SELECT profile_json FROM players WHERE name=?', (name,)).fetchone()
        version = profile_version(row[0]) if row else None
        if version != daemon._profile_versions.get(name) or name in daemon._weekly_refresh_required:
            return False
        player = daemon.players[name]
        binding = db.execute('SELECT connection_name, owner_token, vault_b64 FROM player_vaults WHERE name=?',
                             (name,)).fetchone()
        if binding or player.get('vault_connection') or player.get('vault_b64'):
            if (not binding or (binding[0] or '') != (player.get('vault_connection') or '')
                    or vaults.token_id(binding[1]) != vaults.token_id(player.get('owner_token'))
                    or binding[2] != player.get('vault_b64')):
                return False
        store.save_players_unlocked({name: player}, versions=versions)
    daemon._profile_versions.update(versions)
    daemon._dirty_players.discard(name)
    return True


def _confirmed(daemon, row, name, previous):
    """Compare arrival against the durable owner, including split-name saves."""
    if not name.strip() or name.strip() != name:
        return False
    store = daemon.cluster_store
    with store.lock, store._use_conn_unlocked() as db:
        owners = vaults.stored_owners(db)
        explicit = db.execute('SELECT connection_name FROM player_vaults WHERE name=?', (name,)).fetchone()
    bound = explicit and explicit[0]
    key = row.get('name') or name
    if any(other != name and (folded(other) == folded(name) or folded(old) == folded(key))
           for other, (old, _) in owners.items()):
        return False
    if not bound and previous and not transit.same_session(previous, row):
        return False
    if owners and (bound or name not in owners):
        session = vaults.roster([row])
        export = level_checkpoint.capture(daemon, session)
        token = vaults.token_id(export[name][1])
        if bound and vaults.token_id(owners[name][1]) != token:
            return False
        if any(other != name and vaults.token_id(old) == token for other, (_, old) in owners.items()):
            return False
        if not transit.matches_roster(row, daemon.host.state('netstatus')['clients'], numeric_guard=False):
            return False
    return _resume(daemon, name, owners)


def select(daemon, clients, collisions=None, *, incomplete=False):
    names, keys, present = collisions if collisions is not None else conflicts([clients])
    slots = Counter(c.get('id') for c in clients)
    held, accepted, identities = set(), [], {}
    blocked_senders = set()
    for row in clients:
        guest = row.get('guest') or {}
        name = character(row)
        key = row.get('name') or name
        prior = daemon._guest_sessions.get(name)
        blocked = (incomplete or folded(name) in names or folded(key) in keys
                   or slots[row.get('id')] > 1)
        if not blocked and name and guest.get('id'):
            identity = dict(id=row.get('id'), name=row.get('name'), address=row.get('address'),
                            guest=dict(id=guest.get('id'), name=guest.get('name')))
            continuing = prior and transit.same_session(prior, row)
            retry = name in daemon._level_retry
            if name in daemon._weekly_refresh_required and (not continuing or name not in daemon._active_guest_names):
                blocked = True
            elif prior and name in daemon._active_guest_names and not level_checkpoint.present(guest):
                blocked = True
            elif not retry and (not continuing or folded(name) in daemon._held_profiles):
                try:
                    blocked = not _confirmed(daemon, row, name, prior)
                except (KeyError, ValueError, TypeError, AttributeError, RuntimeError, OSError, sqlite3.Error):
                    blocked = True
            if not blocked and (continuing or retry):
                blocked = not level_checkpoint.confirm(daemon, name, identity, guest)
            if not blocked:
                identities[name] = identity
        if blocked:
            held.add(folded(name))
            blocked_senders.add(row.get("id"))
            daemon._clear_pending_menus_for(name, cid=row.get('id'), invoke_dismiss=True)
        else:
            accepted.append(row)
    # Never evict unsaved work on a failed poll or while another area still
    # sees the name. A complete departure can release the original cache.
    for name in daemon._active_guest_names | daemon._dirty_players | daemon._weekly_refresh_required:
        key = folded(name)
        # A disconnected character cannot use the menu to retry a failed
        # weekly read. Keep their working copy until it can be reconciled.
        if name in daemon._weekly_refresh_required and name not in identities:
            held.add(key)
        elif key in names or incomplete:
            held.add(key)
        elif key in daemon._held_profiles and name not in identities:
            if key not in present:
                try:
                    if _resume(daemon, name):
                        daemon._level_retry.pop(name, None)
                        continue
                except (KeyError, ValueError, RuntimeError, OSError, sqlite3.Error):
                    pass
            held.add(key)
    daemon._held_senders = blocked_senders
    if held and held != daemon._held_profiles:
        daemon.events.append('[SAVE] Character progress paused. Check the live character, save storage and ownership.')
        daemon.events = daemon.events[-20:]
    for name, prior in daemon._guest_sessions.items():
        if folded(name) in held:
            identities[name] = prior
    daemon._guest_sessions = identities
    daemon._held_profiles = held
    return [c for c in accepted if folded(character(c)) not in held]


def held(daemon, name):
    return folded(name) in getattr(daemon, '_held_profiles', set())


def paused(daemon, name):
    # A second hold would prevent reopening the weekly menu to recover.
    return name in getattr(daemon, '_weekly_refresh_required', ()) or held(daemon, name)


def gameplay_events(events, clients):
    by_id = {c.get('id'): c for c in clients}
    for event in events or ():
        row = by_id.get(event.get('clientId'))
        if not row:
            continue
        actor = (row.get('guest') or {}).get('id')
        if actor and event.get('actorId', actor) == actor:
            yield event


def save_uncontested(daemon, clients):
    from . import travel_profiles

    # A duplicate prevents a bulk export. A separate verified guest can still save.
    total = 0
    for client in clients:
        name = character(client)
        if (not name or held(daemon, name) or name in daemon._weekly_refresh_required
                or not (client.get('guest') or {}).get('id')):
            continue
        try:
            if daemon._recently_evicted.get(name, 0) > time.monotonic():
                continue
            session = vaults.roster([client])
            travel_profiles.read(daemon, name)
            snapshot = level_checkpoint.capture(daemon, session)
            if transit.connected(daemon, client):
                vaults.persist(daemon, snapshot, check_revision=True)
                total += 1
        except (AttributeError, KeyError, TypeError, ValueError, RuntimeError, OSError):
            continue
    daemon._last_vault_sync = time.monotonic()
    return total
