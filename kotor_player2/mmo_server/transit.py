"""Session-bound transfer scheduling. Never block a shard worker on another boot."""
from concurrent.futures import Future, TimeoutError
from contextlib import contextmanager
import threading
import time
from typing import NamedTuple


def snapshot(entry):
    # Neither mutable player state nor the live guest dict belongs to a delayed request.
    return dict(id=entry.get('id'), name=entry.get('name'), address=entry.get('address'),
                guest=dict(entry.get('guest') or {}))


def same_session(original, current):
    guest = original.get('guest') or {}
    live = current.get('guest') or {}
    return (original.get('id') is not None and original['id'] == current.get('id')
            and original.get('name') == current.get('name')
            and guest.get('name') and guest['name'] == live.get('name')
            and guest.get('id') == live.get('id')
            and original.get('address') == current.get('address'))


def traveller_for_click(clients, event):
    """Match the native connection and actor, then freeze the character for the menu."""
    current = next((client for client in clients if client.get('id') == event.get('clientId')), None)
    actor = (current or {}).get('guest') or {}
    if (not actor.get('id') or event.get('actorId') != actor['id']
            or (current.get('name') or actor.get('name')) != event.get('player')
            or not matches_roster(current, clients)):
        return None
    return snapshot(current)


def ship_actions(source, entry, actions):
    """A row belongs to the traveller who opened this menu, including submenus."""
    original = snapshot(entry)

    def bind(action):
        def choose():
            try:
                if not connected(source, original):
                    return False
            except (RuntimeError, OSError, AttributeError):
                return False
            return action()
        return choose

    return [bind(action) for action in actions]


def live_roster(source, entry):
    from . import admission

    try:
        clients = admission.checked_roster(source.host.state('netstatus'))['clients']
    except ValueError:
        return None
    return clients if matches_roster(entry, clients) else None


def connected(source, entry):
    return live_roster(source, entry) is not None


def matches_roster(entry, clients, *, numeric_guard=True):
    character = (entry.get('guest') or {}).get('name')
    key = entry.get('name') or character
    if not key or not character or not key.strip() or not character.strip():
        return False
    # Legacy native redirect resolves a name before a numeric connection ID.
    for client in clients:
        name = client.get('name') or (client.get('guest') or {}).get('name')
        if same_session(entry, client):
            continue
        if ((numeric_guard and str(name) == str(entry.get('id'))) or client.get('id') == entry.get('id')
                or (name or '').strip().casefold() == key.strip().casefold()
                or ((client.get('guest') or {}).get('name') or '').strip().casefold() == character.strip().casefold()):
            return False
    return sum(bool(same_session(entry, client)) for client in clients) == 1


class Departure(NamedTuple):
    destination: str
    character: str
    connection: str


def identity(entry):
    character = (entry.get('guest') or {}).get('name') or ''
    return character, entry.get('name') or character


class Transit:
    """Own boot futures and deferred connections under the coordinator's lock."""

    def __init__(self, lock):
        self.lock = lock
        self.booting = {}
        self.pending = []
        self.active = {}  # Character to Departure, including synchronous startup.
        self.arrival_names = {}  # Preserve exact spelling until the original guest arrives.
        self.arrival_keys = {}
        self.arrivals = {}
        self.expires = {}
        self.redirect_gate = threading.RLock()
        self.draining = []
        self.restart_owner = None
        self.closed = False

    @property
    def paused(self):
        return self.closed or self.restart_owner is not None

    def reserve(self, entry, destination):
        character, connection = identity(entry)
        self.active[character.lower()] = Departure(destination, character, connection)

    def owns(self, entry, destination):
        character, connection = identity(entry)
        return self.active.get(character.lower()) == Departure(destination, character, connection)

    def redirected(self, name):
        # The caller still holds the active reservation until dispatch returns.
        trip = self.active[name]
        self.arrivals[name] = trip.destination
        self.arrival_names[name] = trip.character
        self.arrival_keys[name] = trip.connection
        self.expires[name] = time.monotonic() + 120.0

    def expire(self, now):
        for name, deadline in list(self.expires.items()):
            if deadline <= now:
                self.arrived(name)

    def arrived(self, name):
        self.arrivals.pop(name, None)
        self.arrival_names.pop(name, None)
        self.arrival_keys.pop(name, None)
        self.expires.pop(name, None)

    def matches_arrival(self, name, client):
        guest = client.get('guest') or {}
        key = client.get('name') or guest.get('name')
        return (client.get('welcomed') and guest.get('id')
                and str(guest.get('name') or '').lower() == name
                and self.arrival_names.get(name, guest.get('name')) == guest.get('name')
                and self.arrival_keys.get(name, key) == key)

    def observe_arrivals(self, key, clients, observed):
        for client in clients:
            name = str((client.get('guest') or {}).get('name') or '').lower()
            if (self.matches_arrival(name, client) and name in observed
                    and observed[name] == self.expires.get(name) and self.arrivals.get(name) == key):
                self.arrived(name)

    def busy(self, key):
        return (self.paused or self.active or key in self.arrivals.values()
                or any(item['dest_key'] == key for queue in (self.pending, self.draining) for item in queue))

    @contextmanager
    def restart(self):
        with self.lock:
            self.expire(time.monotonic())
            allowed = not (self.paused or self.booting or self.pending or self.draining or self.active or self.arrivals)
            if allowed:
                self.restart_owner = threading.get_ident()
        try:
            yield allowed
        finally:
            if allowed:
                with self.lock:
                    self.restart_owner = None

    def begin(self, plan, future=None):
        """Reserve a single slot before releasing the lock, even for synchronous boot."""
        if self.closed or self.restart_owner not in (None, threading.get_ident()):
            raise RuntimeError('Cluster unavailable during shutdown or restart')
        key = plan['shard_key']
        if key in self.booting:
            raise RuntimeError('Destination already starting')
        if future is None:
            future = Future()
            future.set_running_or_notify_cancel()
        ticket = dict(shard_key=key, zone_id=plan['zone_id'], port=plan['port'],
                      save_slot=plan['save_slot'], future=future, waiters=[], started_at=time.monotonic())
        self.booting[key] = ticket
        return ticket

    def finish(self, key, ticket, result, register):
        """One observer consumes the result. Other observers never close the live host."""
        if self.booting.get(key) is not ticket:
            return False
        register(result)
        self.booting.pop(key)
        for source, entry, name in ticket['waiters']:
            self.pending.append(dict(kind='ready', source_daemon=source, guest_entry=entry,
                                     gname=name, dest_key=key))
        return True

    def complete(self, key, ticket, registered, register, release, report):
        # Startup can itself take the lock. Wait outside it, then let just
        # one observer register or retire the result and report any failure.
        try:
            result = ticket['future'].result()
        except BaseException as exc:
            with self.lock:
                owner = self.booting.get(key) is ticket
                if owner:
                    self.booting.pop(key)
            if owner:
                report(key, ticket, exc)
            raise

        failure = None
        with self.lock:
            try:
                self.finish(key, ticket, result, register)
            except Exception as exc:
                failure = exc
                self.booting.pop(key, None)
            live = registered.get(key) is result
            if self.closed or (not live and failure is None):
                raise RuntimeError('Destination was retired during startup')
        if failure is not None:
            if not live:
                release(result)
            report(key, ticket, failure)
            raise failure
        return result

    @staticmethod
    def retire(ticket, release, timeout=5.0):
        future = ticket['future']
        if future.cancel():
            return

        def release_finished(done):
            if not done.cancelled() and done.exception() is None:
                release(done.result())

        try:
            future.result(timeout=timeout)
        except TimeoutError:
            future.add_done_callback(release_finished)
        except Exception:
            return  # The worker handles any partially initialized host.
        else:
            release_finished(future)

    def _waiting(self):
        for key, ticket in self.booting.items():
            for source, entry, _ in ticket['waiters']:
                yield source, entry, key, False
        for queue in (self.pending, self.draining):
            for item in queue:
                yield (item['source_daemon'], item['guest_entry'], item['dest_key'],
                       queue is self.draining and item is queue[0])

    def queued_destination(self, source, entry):
        return next((key for owner, original, key, _ in self._waiting()
                     if source is owner and same_session(original, entry)), None)

    def has_pending_identity(self, entry):
        """Under the coordinator lock, report whether any active or queued trip overlaps this guest."""
        from .admission import folded

        character, connection = identity(entry)
        name, key = folded(character), folded(connection)
        if not name or not key:
            return False

        def overlaps(other, native):
            return folded(other) == name or folded(native) == key

        if any(overlaps(trip.character, trip.connection) for trip in self.active.values()):
            return True
        return any(overlaps(*identity(original)) for _, original, _, _ in self._waiting())

    def has_pending_name(self, name, key=None):
        """Under the coordinator lock, report whether an active/queued/arrival trip overlaps name or key."""
        from .admission import folded

        fn = folded(name)
        fk = folded(key or name)
        if not fn and not fk:
            return False

        def overlaps(other, native):
            return (fn and folded(other) == fn) or (fk and folded(native) == fk)

        if any(overlaps(trip.character, trip.connection) for trip in self.active.values()):
            return True
        if any(overlaps(*identity(original)) for _, original, _, _ in self._waiting()):
            return True
        for reserved in self.arrivals:
            if overlaps(self.arrival_names.get(reserved, reserved), self.arrival_keys.get(reserved, reserved)):
                return True
        return False

    def available(self, source, entry, shards, *, dispatch=None):
        """Under the coordinator lock, exclude other trips even before a guest is visible."""
        from .admission import folded

        character, connection = identity(entry)
        name, key = folded(character), folded(connection)
        if not name or not key:
            return False

        def overlaps(other, native):
            return folded(other) == name or folded(native) == key

        if any(overlaps(trip.character, trip.connection) for trip in self.active.values()):
            return False
        for owner, original, target, draining in self._waiting():
            if not overlaps(*identity(original)):
                continue
            # Repeated clicks may observe their own trip. Only the drain head may dispatch it.
            if (owner is not source or not same_session(original, entry)
                    or (dispatch is not None and (not draining or dispatch != target))):
                return False
        for reserved, target in self.arrivals.items():
            original = self.arrival_names.get(reserved, reserved)
            native = self.arrival_keys.get(reserved, original)
            if not overlaps(original, native):
                continue
            # A newly arrived player can leave again before the next complete server tick.
            if (shards.get(target, {}).get('daemon') is not source
                    or original != character or native != connection):
                return False
        return True

    def drain(self, now, mux, live, dispatch, error):
        """Take one batch. A failed callback must not discard anyone else's trip."""
        with self.lock:
            if self.paused or self.draining:
                return
            self.draining = list(self.pending)
            self.pending.clear()
            remaining = self.draining
        try:
            for item in remaining.copy():
                if self.paused:
                    break
                key, source, entry = item['dest_key'], item['source_daemon'], item['guest_entry']
                try:
                    deferred = item['kind'] == 'nat_wait'
                    if (deferred and mux is not None and now < item['nat_deadline']
                            and mux.is_ip_transfer_inflight(item['client_ip'])):
                        with self.lock:
                            if not self.paused:
                                self.pending.append(item)
                        continue
                    if not live(source) or not connected(source, entry):
                        error(key, 'character_handoff', 'Original traveller disconnected')
                        error(key, 'handoff_notice', 'Skipped notice to a different connection')
                        continue
                    dispatch(source, entry, key, allow_nat_defer=not deferred, now=now)
                except Exception as exc:
                    error(key, 'transfer_callback', type(exc).__name__)
                finally:
                    with self.lock:
                        remaining.pop(0)
        finally:
            with self.lock:
                remaining.clear()

    def close(self):
        with self.lock:
            self.closed = True
            outstanding = list(self.booting.values())
            self.booting.clear()
            self.pending.clear()
            return outstanding
