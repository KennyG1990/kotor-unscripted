"""Regression tests for Playtest Bugs #256 and #257 Python arrival spacing & !_menu close."""
from __future__ import annotations

import math
import time
from types import SimpleNamespace

from kotor_player2.mmo_director import ZONE_HUB_SPAWN_OVERRIDES
from kotor_player2.mmo_chat.dispatch import ChatDispatchMixin
from kotor_player2.mmo_server.daemon_arrivals import ArrivalsMixin


class _DummyZone:
    def __init__(self, zone_id: str = 'tar_m02aa') -> None:
        self.zone_id = zone_id
        self.game_id = 'k1'
        self.kind = 'hub'


class _DummyArrivalsDaemon(ArrivalsMixin):
    def __init__(self, zone_id: str = 'tar_m02aa') -> None:
        self.zone = _DummyZone(zone_id)
        base = ZONE_HUB_SPAWN_OVERRIDES.get(zone_id, (96.13, 95.13, 0.0))
        self.districts = {
            'hub_plaza': base,
            'frontier_camp': (88.68, 97.78, 0.0),
            'outpost_ridge': (98.0, 94.0, 0.0),
        }
        self._vanilla_entry_pos = base
        self.hub_legends = {
            'p2legend_srv_sith': {'id': 186, 'tag': 'p2legend_srv_sith', 'pos': [88.68, 97.78, 0.0]},
            'p2legend_hub_greeter': {'id': 205, 'tag': 'p2legend_hub_greeter', 'pos': [base[0] + 0.4, base[1], 0.0]},
        }
        self.quest_broker = {'id': 207, 'tag': 'mmo_quest_broker', 'pos': [base[0], base[1] + 0.4, 0.0]}
        self.zone_consignment_vendor = {'id': 208, 'tag': 'p2legend_consign', 'pos': [base[0] - 0.5, base[1], 0.0]}
        self.zone_player_vendors = {
            'stall_1': {'id': 209, 'tag': 'p2stall_1', 'pos': [base[0], base[1] - 0.5, 0.0]},
        }
        self.terminals = {
            'job_board': {'id': 215, 'tag': 'mmo_job_board', 'pos': [base[0] + 0.2, base[1] - 0.3, 0.0]},
        }
        self.moves: list[tuple[str, tuple[float, float, float]]] = []

    def _safe_point(self, pt, clearance: float = 0.75):
        # Quantize slightly & clamp within realistic hub box so test never relies on identity passthrough.
        bx = float(self.districts['hub_plaza'][0])
        by = float(self.districts['hub_plaza'][1])
        x = max(bx - 12.0, min(bx + 12.0, round(float(pt[0]), 2)))
        y = max(by - 12.0, min(by + 12.0, round(float(pt[1]), 2)))
        z = float(pt[2]) if len(pt) >= 3 else 0.0
        return (x, y, z)

    def _move_guest(self, tref: str, dest) -> bool:
        self.moves.append((str(tref), tuple(dest)))
        return True


def test_occupied_arrival_positions_includes_all_hub_actors_and_terminals() -> None:
    d = _DummyArrivalsDaemon('tar_m02aa')
    guest_positions = {
        'PlayBotA': (95.84, 95.83, 0.0),
        'PlayBotB': (88.68, 97.78, 0.0),
    }
    occupied = d._occupied_arrival_positions(guest_positions, 'PlayBotB')
    assert (95.84, 95.83, 0.0) in occupied
    assert (88.68, 97.78, 0.0) in occupied   # Overseer Harkun
    assert (96.53, 95.13, 0.0) in occupied   # hub_greeter
    assert (96.13, 95.53, 0.0) in occupied   # quest_broker
    assert (95.63, 95.13, 0.0) in occupied   # zone_consignment_vendor
    assert (96.13, 94.63, 0.0) in occupied   # zone_player_vendors
    assert (96.33, 94.83, 0.0) in occupied   # terminals (mmo_job_board)


def test_place_arrived_guest_avoids_overlapping_hub_legend_vendor_and_terminal() -> None:
    d = _DummyArrivalsDaemon('tar_m02aa')
    guest_positions = {'PlayBotA': (96.13, 95.13, 0.0)}
    entry = {'id': 226, 'name': 'PlayBotB', 'guest': {'name': 'PlayBotB', 'position': [88.68, 97.78, 0.0]}}
    d._place_arrived_guest(
        entry,
        'PlayBotB',
        '226',
        idx=1,
        guest_positions=guest_positions,
        needs_kit=False,
        moved_district=False,
    )
    assert len(d.moves) == 1
    placed = guest_positions['PlayBotB']
    for occ in d._occupied_arrival_positions({'PlayBotA': (96.13, 95.13, 0.0)}, 'PlayBotB'):
        assert math.hypot(placed[0] - occ[0], placed[1] - occ[1]) >= d.ARRIVAL_ACCEPT_SEPARATION


def test_hub_spawn_override_zone_separates_batch_arrivals_from_hub_props_and_each_other() -> None:
    override_zone = next(iter(ZONE_HUB_SPAWN_OVERRIDES))
    d = _DummyArrivalsDaemon(override_zone)
    base = ZONE_HUB_SPAWN_OVERRIDES[override_zone]
    guest_positions: dict[str, tuple[float, float, float]] = {}
    for idx, name in enumerate(('BotA', 'BotB', 'BotC')):
        cid = 300 + idx
        entry = {'id': cid, 'name': name, 'guest': {'name': name, 'position': list(base)}}
        d._place_arrived_guest(
            entry,
            name,
            str(cid),
            idx=idx,
            guest_positions=guest_positions,
            needs_kit=False,
            moved_district=False,
        )
    assert len(guest_positions) == 3
    names = list(guest_positions)
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            pi, pj = guest_positions[names[i]], guest_positions[names[j]]
            assert math.hypot(pi[0] - pj[0], pi[1] - pj[1]) >= d.ARRIVAL_ACCEPT_SEPARATION
        others = d._occupied_arrival_positions(guest_positions, names[i])
        for occ in others:
            pi = guest_positions[names[i]]
            assert math.hypot(pi[0] - occ[0], pi[1] - occ[1]) >= 1.1


def test_menu_close_chat_command_clears_pending_menu_and_invokes_dismiss() -> None:
    dismissed: list[str] = []

    class _DummyChatDaemon(ChatDispatchMixin):
        def __init__(self) -> None:
            self.zone = _DummyZone('tar_m02aa')
            self.hub_legends = {}
            self.seen_chat_events_window = []
            self._active_guest_names = set()
            self.config = SimpleNamespace(admin_players=())
            self._chat_seen = set()
            self._pending_menus = {
                101: SimpleNamespace(
                    cid=101,
                    player_name='PlayBotA',
                    ttl=60.0,
                    created_at=time.monotonic() - 1.0,
                    nonce='abc',
                    origin_pos=None,
                    max_dist=0.0,
                    on_dismiss=lambda: dismissed.append('closed'),
                )
            }
            self.host = SimpleNamespace(state=lambda _what='': {'events': []})

        def _client_key_for_guest(self, speaker: str, guest: dict) -> int:
            return int(guest.get('id') or 0)

        def _invoke_menu_dismiss(self, entry) -> None:
            cb = getattr(entry, 'on_dismiss', None)
            if callable(cb):
                cb()

    d = _DummyChatDaemon()
    clients = [{'id': 101, 'name': 'PlayBotA', 'guest': {'id': 101, 'name': 'PlayBotA', 'position': [95.0, 95.0, 0.0]}}]
    d._process_chat_and_clicks(
        {'clients': clients, 'legends': []},
        chat_events=[{'sender': 101, 'name': 'PlayBotA', 'text': '!_menu close', 'time': 1.0}],
    )
    assert dismissed == ['closed']
    assert 101 not in d._pending_menus
