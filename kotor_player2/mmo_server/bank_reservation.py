"""Pin the bank selection through host I/O and both guarded SQLite commits."""
from copy import deepcopy
from dataclasses import dataclass
import hashlib

from . import bank_state, travel_profiles


@dataclass(frozen=True)
class Selection:
    revision: bytes | None
    vault: tuple
    balance: int
    items: list
    pending: dict | None


def select(daemon, name, player):
    vault = tuple(player.get(k) for k in ('vault_connection', 'owner_token', 'vault_b64'))
    return Selection(daemon._profile_versions.get(name), vault, player.get('bank_credits', 0),
                     deepcopy(player.get('bank_items', [])), deepcopy(player.get('bank_pending')))


def commit(daemon, name, player, expected, ticket, snapshot, **changes):
    """A refreshed revision never authorizes an old click, even on the same dict."""
    store = daemon.cluster_store
    versions = {}
    if snapshot:
        key, token, payload = snapshot[name]
        changes.update(owner_token=token, vault_b64=payload, vault_connection=key)
        if ticket is None:
            changes['bank_snapshot'] = hashlib.sha256(payload.encode('ascii')).hexdigest()
    with store.lock:
        if (daemon.players.get(name) is not player or not bank_state.readable(player)
                or not bank_state.readable({**player, **changes}) or select(daemon, name, player) != expected
                or ('bank_pending' in player) != (expected.pending is not None)):
            raise ValueError('Bank selection changed')
        fields = set(changes) | {'bank_pending'}
        old = {key: player[key] for key in fields if key in player}
        try:
            with store.transaction_unlocked():
                travel_profiles.check_batch(daemon, [name], refresh=False)
                player.update(changes)
                if ticket is None:
                    del player['bank_pending']
                else:
                    player['bank_pending'] = deepcopy(ticket)
                daemon._dirty_players.add(name)
                daemon._save_players(names=[name], transaction_versions=versions, write_vaults=bool(snapshot))
        except BaseException:
            for key in fields:
                player.pop(key, None)
            player.update(old)
            raise
        daemon._profile_versions.update(versions)
        result = select(daemon, name, player)
    if snapshot:
        on_persisted = getattr(daemon, '_on_vault_persisted', None)
        if callable(on_persisted):
            try:
                on_persisted([name])
            except Exception:
                pass
    return result
