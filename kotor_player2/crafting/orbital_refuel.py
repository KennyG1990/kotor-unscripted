"""Keep automatic fuel purchases and their harvester cycles in one commit."""
from contextlib import nullcontext
from copy import deepcopy
import sqlite3

from ..cluster_store import transaction_held
from ..crafting_storage import CraftingConflict
from ..mmo_server import travel_profiles, vaults


class RefuelBatch:
    """One harvester tick. Quote against copies and publish only after commit."""

    def __init__(self, manager, daemon):
        self.manager = manager
        self.daemon = daemon
        self.charges = {}
        self.sources = {}

    def begin(self):
        try:
            if not self.manager._load_background_unlocked():
                return False
        except (sqlite3.Error, OSError):
            self.manager._pause_unlocked()
            return False
        self.before = self.manager.data
        if not self.before['harvesters']:
            return False
        # Keep the last clean snapshot even if storage stays offline after rollback.
        self.manager.data = deepcopy(self.before)
        return True

    def _guard(self):
        lock = self.daemon.cluster_store.lock
        return nullcontext() if lock is self.manager.lock else lock

    def profile(self, owner):
        daemon = self.daemon
        if not owner:
            raise travel_profiles.Paused
        with self._guard():
            try:
                travel_profiles._snapshot(daemon, owner, daemon.cluster_store)
            except (sqlite3.Error, OSError, ValueError):
                self.manager._pause_unlocked()
                raise travel_profiles.Paused from None
            record = daemon.players.get(owner)
            if record is None:
                # A craft-only owner has no fleet. The existing rig can still run dry.
                return {}
            if record.get('name') != owner:
                raise travel_profiles.Paused
            return deepcopy(record)

    def quote(self, owner, planet):
        from .. import mmo_ship_fleet as fleet

        source = self.charges.get(owner)
        if source is None:
            source = self.profile(owner)
        if not source:
            return 0
        # Pricing normalizes crew fields on its scratch copy. Persist only
        # the escrow change, keeping the loaded profile and cache identical.
        scratch = deepcopy(source)
        cost = fleet.orbital_refuel_cost(self.daemon, scratch, planet)
        if cost:
            if self.manager.cluster_store is not self.daemon.cluster_store:
                raise travel_profiles.Paused
            self.sources.setdefault(owner, source)
            self.charges[owner] = dict(source, ship_fuel_escrow=scratch['ship_fuel_escrow'] - cost)
        return cost

    def commit(self):
        try:
            if not self.charges:
                self.manager._save_unlocked()
                return True
            daemon = self.daemon
            store = daemon.cluster_store
            versions = {}
            with self._guard():
                with store.transaction_unlocked():
                    travel_profiles.check_batch(daemon, self.charges, refresh=False)
                    if any(daemon.players.get(k) != row for k, row in self.sources.items()):
                        raise CraftingConflict('Crafting profile changed during refueling.')
                    count = store.save_players_unlocked(self.charges, versions=versions)
                    if count != len(self.charges):
                        raise CraftingConflict('Incomplete crafting owner update.')
                    revision = store.save_crafting_unlocked(self.manager.data, expected=self.manager._revision)
                for name, row in self.charges.items():
                    daemon.players[name]['ship_fuel_escrow'] = row['ship_fuel_escrow']
                daemon._profile_versions.update(versions)
                self.manager._revision = revision
        except (sqlite3.Error, OSError, CraftingConflict, travel_profiles.Paused, vaults.OwnerConflict):
            self.manager.data = self.before
            self.manager._pause_unlocked()
            return False
        return True


def nested(manager, daemon):
    store = getattr(daemon, 'cluster_store', None)
    return transaction_held(manager.lock) or (store is not None and transaction_held(store.lock))
