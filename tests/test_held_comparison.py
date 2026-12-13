"""An offline comparison must not change the world it inspects."""
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from kotor_player2 import server_guard
from kotor_player2.cluster_store import ClusterStore
from tools import compare_held_progress as report
import test_held_recovery
import test_travel_handoff

route = test_travel_handoff.route


def fingerprint(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in root.rglob('*') if p.is_file()}


@pytest.fixture
def world(route):
    cluster = test_held_recovery.conflict(route)
    route[1].players['Aria']['active_quest'] = {'detail': 'PRIVATE'}
    assert cluster.shutdown().saved == 1
    root = cluster.state_dir
    record, = test_held_recovery.files(root)
    return root, record


def test_fresh_process_compares_real_shutdown_without_writes(world):
    root, record = world
    before = fingerprint(root)
    result = subprocess.run([sys.executable, str(Path(report.__file__)), str(root)],
                            capture_output=True, text=True, check=True, timeout=25)
    assert 'Aria' not in result.stdout and 'PRIVATE' not in result.stdout
    assert 'owner_token' not in result.stdout and str(root) not in result.stdout
    row, = json.loads(result.stdout)['records']
    assert row['record'] == record.stem
    assert row['base_revision'] == 'changed'
    assert row['current']['bank_credits'] == 444
    assert row['paused']['bank_credits'] == 891
    assert row['changed_fields'] >= 2
    assert report.compare(root, names=True) == [dict(row, character='Aria')]
    assert fingerprint(root) == before


def test_multiple_versions_missing_and_unobserved_profiles(world):
    root, record = world
    original = json.loads(record.read_bytes())
    for i, (name, base) in enumerate([('Aria', original['base_revision']), ('Missing', 'a'*64), ('New', None)]):
        copy = dict(original, captured_ns=original['captured_ns']+i+1,
                    profile={'name': name, 'bank_credits': 0}, base_revision=base)
        record.with_name(f'{i:032x}.json').write_text(json.dumps(copy))
    before = fingerprint(root)
    rows = report.compare(root)
    assert [r['character'] for r in rows] == ['Character 1', 'Character 1', 'Character 2', 'Character 3']
    assert [r['base_revision'] for r in rows] == ['changed', 'changed', 'missing', 'never observed']
    assert rows[-1]['paused'] == {'last_level': None, 'bank_credits': 0}
    assert rows[-1]['current']['bank_credits'] is None
    assert fingerprint(root) == before


def test_unchanged_base_does_not_imply_profiles_match(route):
    cluster, src, ship, entry = route
    cluster.step_all()
    src._ensure_player('Aria', mark_dirty=True)['bank_credits'] = 891
    ship.host.clients = [dict(id=8, name='Extra', guest=dict(id=12, name='Aria'))]
    cluster.step_all()
    assert cluster.shutdown().saved == 1
    row, = report.compare(cluster.state_dir)
    assert row['base_revision'] == 'same' and row['changed_fields'] > 0


def test_empty_world_is_read_only(tmp_path):
    with ClusterStore(tmp_path):
        pass
    before = fingerprint(tmp_path)
    assert report.compare(tmp_path) == []
    assert fingerprint(tmp_path) == before


@pytest.mark.parametrize('issue', [
    'other_world', 'other_record', 'missing_db', 'missing_marker', 'broken_json', 'duplicate_field',
    'invalid_name', 'bad_base', 'boolean_bank', 'string_level', 'wrong_version', 'incomplete', 'float',
    'cluster.db-wal', 'cluster.db-journal', 'cluster.db-shm', 'rcon.json', 'launcher-session',
])
def test_bad_or_busy_world_fails_closed_without_private_output(world, tmp_path, capsys, issue):
    root, path = world
    data = json.loads(path.read_bytes())
    if issue == 'other_world':
        other = tmp_path / 'replacement'
        with ClusterStore(other):
            pass
        (root / 'cluster.db').write_bytes((other / 'cluster.db').read_bytes())
    elif issue == 'missing_db':
        (root / 'cluster.db').rename(root / 'missing')
    elif issue == 'missing_marker':
        (root / 'cluster.db.world').rename(root / 'missing')
    elif issue == 'broken_json':
        path.write_bytes(b'PRIVATE')
    elif issue == 'duplicate_field':
        path.write_text('{"world":"PRIVATE",' + json.dumps(data)[1:])
    elif issue == 'incomplete':
        path.with_suffix('.pending').write_text('partial')
    elif issue in ('cluster.db-wal', 'cluster.db-journal', 'cluster.db-shm', 'rcon.json', 'launcher-session'):
        (root / issue).write_bytes(b'PRIVATE')
    else:
        if issue == 'other_record':
            data['world'] = '0'*32
        if issue == 'invalid_name':
            data['profile']['name'] = ''
        if issue == 'wrong_version':
            data['format'] = True
        if issue == 'bad_base':
            data['base_revision'] = 'PRIVATE'
        if issue == 'boolean_bank':
            data['profile']['bank_credits'] = True
        if issue == 'string_level':
            data['profile']['last_level'] = '7'
        if issue == 'float':
            data['profile']['other'] = float('nan')
        path.write_text(json.dumps(data))
    before = fingerprint(root)
    assert report.main([str(root)]) == 1
    output = capsys.readouterr()
    assert not output.out and 'unavailable' in output.err
    assert not any(value in output.err for value in ('PRIVATE', 'Aria', str(root)))
    assert fingerprint(root) == before


def test_change_during_read_refuses_entire_result(world, monkeypatch):
    root, path = world
    original = report._difference
    def changed(db, row):
        result = original(db, row)
        path.write_bytes(path.read_bytes() + b' ')
        return result
    monkeypatch.setattr(report, '_difference', changed)
    with pytest.raises(report.Unavailable):
        report.compare(root)


def test_busy_installation_exclusion_is_retained(world, tmp_path):
    root, _ = world
    install = tmp_path / 'install'
    install.mkdir()
    with server_guard.reserve(install):
        with pytest.raises(server_guard.Unavailable):
            report.compare(root, install=install)
    assert len(report.compare(root, install=install)) == 1


@pytest.mark.parametrize('case', ['alias_only', 'duplicate', 'two_records', 'foreign', 'schema', 'players'])
def test_ambiguous_or_wrong_world_is_not_a_missing_character(world, case):
    root, path = world
    if case == 'foreign':
        path.parent.rename(root / ('held-progress-' + 'f'*32))
    elif case == 'two_records':
        row = json.loads(path.read_bytes())
        row['profile']['name'] = 'ARIA'
        path.with_name('b'*32 + '.json').write_text(json.dumps(row))
    else:
        db = sqlite3.connect(root / 'cluster.db')
        try:
            if case == 'alias_only':
                db.execute("UPDATE players SET name='ARIA'")
            elif case == 'duplicate':
                db.execute("INSERT INTO players SELECT ' Aria ',profile_json,updated_at FROM players")
            elif case == 'schema':
                db.execute("UPDATE schema_meta SET value='2' WHERE key='schema_version'")
            else:
                db.execute('DROP TABLE players')
                path.unlink()
            db.commit()
        finally:
            db.close()
    before = fingerprint(root)
    assert report.main([str(root)]) == 1
    assert fingerprint(root) == before


def test_no_base_is_not_a_changed_revision(world):
    root, path = world
    row = json.loads(path.read_bytes())
    row['base_revision'] = None
    path.write_text(json.dumps(row))
    result, = report.compare(root)
    assert result['base_revision'] == 'never observed'
    assert result['current']['bank_credits'] == 444


def test_explicit_missing_install_never_creates_a_guard(world, tmp_path):
    root, _ = world
    install = tmp_path / 'unknown'
    assert report.main([str(root), '--install', str(install)]) == 1
    assert not install.exists()


def test_implicit_launcher_guard_blocks_inspection(tmp_path):
    root = tmp_path / 'local' / 'sandbox-server'
    with ClusterStore(root):
        pass
    with server_guard.reserve(tmp_path):
        if sys.platform == 'win32':
            root = tmp_path / 'LOCAL' / 'SANDBOX-SERVER'
        assert report.main([str(root)]) == 1
