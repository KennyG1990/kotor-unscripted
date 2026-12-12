"""One companion session can have multiple controllers, but only one Player2 health clock."""
from concurrent.futures import Future
from dataclasses import dataclass
from threading import Lock

from . import backend
from .player2 import Player2Error


_SKIPPED = object()


@dataclass
class Probe:
    key: tuple
    started: float
    future: Future
    reported: bool = False

    def unsent(self):
        f = self.future
        return f.done() and (f.cancelled() or (f.exception() is None and f.result() is _SKIPPED))


class HealthClock:
    def __init__(self):
        self.lock = Lock()
        self.latest = {}

    def request(self, key, now, submit):
        with self.lock:
            # Keep in-flight calls and the last minute only. A cancelled worker never ran.
            self.latest = {k: p for k, p in self.latest.items() if not p.unsent()
                           and (not p.future.done() or now - p.started < 60)}
            if key not in self.latest:
                self.latest[key] = Probe(key, now, submit())
            return self.latest[key]

    def current(self, probe):
        with self.lock:
            return self.latest.get(probe.key) is probe

    def first_report(self, probe):
        with self.lock:
            if probe.reported or self.latest.get(probe.key) is not probe:
                return False
            probe.reported = True
            return True


def _request_health(self, game_id, now):
    """Startup and gameplay share a result. The initiating controller owns the worker."""
    provider = backend.provider(self.root)
    key = (provider, game_id)
    clock = self._health_clock
    if provider == 'player2' and self.company is not None:
        clock = self.company.health_clock

    def ping():
        # Client creation reads settings again on the worker. Never use a slot
        # reserved for one service or registration to contact another.
        client = self.client_factory(game_id)
        route = getattr(getattr(client, 'route', None), 'provider', None)
        actual = getattr(client, 'game_client_id', None)
        if isinstance(route, str) and route != provider:
            return _SKIPPED
        if isinstance(actual, str) and actual != game_id:
            return _SKIPPED
        return client.health()

    probe = clock.request(key, now, lambda: self.health_executor.submit(ping))
    self._health_request = clock, probe
    self._last_health_key = key
    self._next_health_context = now + 2
    self.last_health = probe.started
    self.health_pending = probe.future
    return probe.future


def _heartbeat(self, now):
    """Finish a pending check off the game thread and schedule at most one per minute."""
    if self.health_pending and not self.health_pending.done():
        return
    if self.state['mode'] != 'player2':
        self._health_request = self.health_pending = self._last_health_key = None
        return

    # Bound reads of the provider settings on the 150 ms game loop.
    if not self.health_pending and now < self._next_health_context and now - self.last_health < 60:
        return
    game_id = self.profile.snapshot()['game_client_id']
    key = (backend.provider(self.root), game_id)
    self._next_health_context = now + 2
    if self.health_pending:
        clock, probe = self._health_request
        self._health_request = self.health_pending = None
        if probe.unsent():
            self._last_health_key = None
            if (not probe.future.cancelled() and key == probe.key
                    and clock.current(probe)):
                # An installed registration may have changed while this profile is bound.
                return
        elif key == probe.key and clock.current(probe):
            try:
                said = probe.future.result()
                self._set(player2=said if said.startswith('OpenRouter') else 'Player2 app '+said+' reachable.')
                if key[0] == 'player2' and clock.first_report(probe):
                    self.outage.reachable()
            except Exception as error:
                self._set(player2=str(error))
                if isinstance(error, Player2Error) and clock.first_report(probe):
                    self.outage.failed(error)
    if key == self._last_health_key and now - self.last_health < 60:
        return
    if not game_id:
        self._set(player2='No Game Client ID saved.')
        return
    self._request_health(game_id, now)
