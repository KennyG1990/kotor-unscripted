"""STAB-3 recovery using only scratch SQLite databases."""
from pathlib import Path
import subprocess
import sys

from kotor_player2.timeline import Timeline


def test_committed_changes_survive_abrupt_exit_and_fork(tmp_path):
    path = tmp_path / 'history.db'
    child = """
from kotor_player2.timeline import Timeline
import os, sys
store = Timeline(sys.argv[1])
store.keep(1, 600, dict(sheet='A', trust=31, goal='home', promise='return', history=['past']))
store.keep(1, 610, dict(sheet='A', trust=20, history=['future']))
for n in range(201):
    store.keep(1, 3000+n, dict(sheet='A', trust=n))
store.keep(2, 720, dict(sheet='B', trust=12))
os._exit(37)
"""
    result = subprocess.run([sys.executable, '-B', '-c', child, str(path)],
                            cwd=Path(__file__).resolve().parents[1], timeout=30)
    assert result.returncode == 37
    store = Timeline(path)
    try:
        expected = dict(sheet='A', trust=31, goal='home', promise='return', history=['past'])
        assert store.at([(1, None)], 609) == (expected, 600)
        assert store.at([(3, None), (1, 600)], 800) == (expected, 600)
        assert store.first_person([1]) == (expected, 600)
        assert store.at([(2, None)], 720) == (dict(sheet='B', trust=12), 720)
        assert store.at([(2, None)], 719) is None
        store.keep(3, 701, dict(sheet='A', trust=7))
        assert store.at([(1, None)], 701)[0]['trust'] == 20
    finally:
        store.close()
