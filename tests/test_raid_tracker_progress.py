"""The Comlink tracker reads the same progress that travel gates use."""
import json
import subprocess
import sys

import pytest

import test_travel_profiles as profiles
from kotor_player2 import mmo_comlink, mmo_raids, network_access
from kotor_player2.mmo_server import admission

route = profiles.route


@pytest.fixture(autouse=True)
def offline(monkeypatch):
    monkeypatch.setattr(network_access, 'detect_lan_ipv4', lambda: '127.0.0.1')


def show(d, row, action):
    if action == 'menu':
        return mmo_comlink.open_raid_attunement_menu(d, 7, 'Aria', row)
    return mmo_raids.format_attunement_status(d, 'Aria', action)


@pytest.mark.parametrize('action', ['menu', '', 'star_forge'])
def test_tracker_earned_unlock_keeps_pending_quest(route, action):
    _, d, _, row = route
    p = profiles.quest(d, reputation={'jedi_order': 260}, hidden_completed=['jedi_order'])
    profiles.quest(d, 'Bryn')
    for _ in range(2):
        assert show(d, row, action)
        assert profiles.progress(p) == 7
    assert profiles.progress(d.cluster_store.load_player('Bryn')) == 1
    with d.cluster_store.lock, d.cluster_store._use_conn_unlocked() as db:
        path = db.execute('PRAGMA database_list').fetchone()[2]
    read = """import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as db:
    print(db.execute("SELECT profile_json FROM players WHERE name='Aria'").fetchone()[0])
"""
    saved = json.loads(subprocess.check_output([sys.executable, '-c', read, path], timeout=10))
    assert saved['raid_attunements'].count('star_forge') == 1
    assert profiles.progress(saved) == 7


@pytest.mark.parametrize('action', ['menu', '', 'star_forge'])
def test_tracker_stops_on_divergent_quest(route, action):
    _, d, _, row = route
    p = profiles.quest(d, reputation={'jedi_order': 260}, hidden_completed=['jedi_order'])
    profiles.other_save(d)
    result = show(d, row, action)
    assert (not result if action == 'menu' else 'paused' in result.lower())
    assert admission.held(d, 'Aria') and not d._pending_menus
    assert profiles.progress(p) == 7
    d._save_players()
    saved = d.cluster_store.load_player('Aria')
    assert profiles.progress(saved) == 12 and not saved['raid_attunements']
