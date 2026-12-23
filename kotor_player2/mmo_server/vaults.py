"""Resolve character profiles to native vaults without relying on an offline display-name entry."""
from __future__ import annotations

from collections import Counter
from typing import NamedTuple


class Session(NamedTuple):
    key: str
    client: int
    actor: int | None
    address: str | None


def roster(clients):
    if not isinstance(clients, list):
        raise ValueError('Invalid roster')
    active, connections, slots, characters = {}, set(), set(), set()
    for client in clients:
        guest = client.get('guest') or {}
        name = guest.get('name')
        key = client.get('name') or name
        cid = client.get('id')
        if (not name or not name.strip() or not key.strip() or cid is None or cid in slots
                or name.casefold() in characters or key.casefold() in connections):
            raise ValueError('Unstable roster')
        active[name] = Session(key, cid, guest.get('id'), client.get('address'))
        characters.add(name.casefold())
        connections.add(key.casefold())
        slots.add(cid)
    return active


def active(host):
    return roster(host.state('netstatus')['clients'])


def token_id(token):
    if isinstance(token, str) and token.isascii() and token.isdecimal():
        digits = token.lstrip('0')
        if 0 < len(digits) <= 20 and int(digits) < 2**64:
            return int(digits)
    return None


def valid(key, token, payload):
    return (isinstance(key, str) and bool(key.strip()) and token_id(token) is not None
            and isinstance(payload, str) and bool(payload.strip()))


def capture(daemon, sessions, *, filtered=False):
    """Select exact active native rows. A bulk export may include offline players."""
    if not sessions:
        return {}
    wanted = {s.key.casefold(): name for name, s in sessions.items()}
    args = [next(iter(sessions.values())).key] if filtered else []
    result = daemon._sandbox_op('vault_export', *args)
    rows = result.get('players')
    if result.get('ok') is not True or not isinstance(rows, list) or (filtered and len(rows) != 1):
        raise ValueError('Missing or ambiguous export')
    snapshots, tokens = {}, set()
    for row in rows:
        key = row.get('name') or ''
        name = wanted.get(key.casefold())
        if name is None:
            continue
        token, payload = str(row.get('token') or ''), row.get('b64')
        if (name in snapshots or key != sessions[name].key or not valid(key, token, payload)
                or token_id(token) in tokens):
            raise ValueError('Incomplete or ambiguous export')
        snapshots[name] = key, token, payload
        tokens.add(token_id(token))
    if snapshots.keys() != sessions.keys():
        raise ValueError('Missing active character')
    return snapshots


def persist(daemon, snapshots, *, check_revision=False):
    if not snapshots:
        return
    from contextlib import nullcontext
    from . import admission, travel_profiles

    if any(
        name.strip().casefold() in getattr(daemon, '_held_profiles', set())
        or admission.service_blocked(daemon, name)
        for name in snapshots
    ):
        raise OwnerConflict('Character ownership unresolved')

    previous = {}
    players = {name: daemon._ensure_player(name, mark_dirty=True) for name in snapshots}
    try:
        with (travel_profiles.writing(daemon, snapshots) if check_revision else nullcontext()) as versions:
            for name, (key, token, payload) in snapshots.items():
                player = players[name]
                previous[name] = {k: player[k] for k in ('owner_token', 'vault_b64', 'vault_connection') if k in player}
                player.update(owner_token=token, vault_b64=payload, vault_connection=key)
            kwargs = {'transaction_versions': versions} if versions is not None else {}
            daemon._save_players(names=list(snapshots), write_vaults=True, **kwargs)
    except Exception:
        for name, original in previous.items():
            player = daemon.players[name]
            for field in ('owner_token', 'vault_b64', 'vault_connection'):
                player.pop(field, None)
            player.update(original)
        raise
    on_persisted = getattr(daemon, '_on_vault_persisted', None)
    if callable(on_persisted):
        try:
            on_persisted(list(snapshots.keys()))
        except Exception:
            pass


def import_plan(daemon):
    """Preflight all owners, including orphaned records, before the first native import."""
    store = getattr(daemon, 'cluster_store', None)
    if store is None:
        owners = {name: (rec.get('vault_connection') or name, str(rec.get('owner_token') or ''))
                  for name, rec in daemon.players.items()}
    else:
        with store.transaction() as conn:
            owners = stored_owners(conn)
    return {name: owner for name, owner in unique_owners(owners).items() if name in daemon.players}


def stored_owners(conn):
    return {name: (key or name, token) for name, key, token in conn.execute(
        'SELECT name, connection_name, owner_token FROM player_vaults')}


def unique_owners(owners):
    keys = Counter(key.casefold() for key, _ in owners.values())
    tokens = Counter(token_id(token) for _, token in owners.values())
    profiles = Counter(name.casefold() for name in owners)
    return {name: (key, token) for name, (key, token) in owners.items()
            if profiles[name.casefold()] == 1
            and keys[key.casefold()] == 1 and token_id(token) and tokens[token_id(token)] == 1}


class OwnerConflict(ValueError):
    """A profile cannot be restored unambiguously."""


def validate_writes(conn, records):
    """Under BEGIN IMMEDIATE, check the complete proposed batch before any writes."""
    changes = {name: (row['vault_connection'], str(row.get('owner_token') or ''))
               for name, row in records.items() if isinstance(row, dict) and row.get('vault_connection')}
    owners = stored_owners(conn)
    for name, row in records.items():
        if name in changes or not isinstance(row, dict):
            continue
        if name in owners and owners[name][0] != name:
            raise OwnerConflict('Missing native character binding')
        if row.get('vault_b64') or row.get('owner_token'):
            owners[name] = name, str(row.get('owner_token') or '')
    for name, (key, token) in changes.items():
        if not valid(key, token, records[name].get('vault_b64')):
            raise OwnerConflict('Incomplete character record')
        old = owners.get(name)
        if old and token_id(old[1]) != token_id(token) and (
                key != name or old[0] != name or conn.execute(
                    'SELECT connection_name FROM player_vaults WHERE name=?', (name,)).fetchone()[0]):
            raise OwnerConflict('Character belongs to a different native owner')
    if not changes.keys() <= unique_owners({**owners, **changes}).keys():
        raise OwnerConflict('Ambiguous vault owner')


def seed(daemon, plan, *, require_ack=False):
    return {name for name, expected in plan.items()
            if daemon.import_player_vault(name, require_ack=require_ack, expected=expected)}
